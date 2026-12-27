import datetime
from collections import defaultdict

from sqlalchemy import String, case, cast, func, select

from backend.db.models import AccessLog, File, Issue, Run, User
from backend.db.session import utcnow

from .integrity import file_inventory

# China Hong Kong LRS, CNY; verified 2026-12-25.
# https://www.aliyun.com/price/detail/oss (China Hong Kong / overseas)
GIB = 1024**3
STANDARD_PACKAGE_GB = 40
STANDARD_PACKAGE_YEARLY_PRICE = 9
# Storage rates: CNY / GiB / month.
STORAGE = {
    'Standard': 0.136,
    'IA': 0.07,
    'Archive': 0.031,
    'ColdArchive': 0.014,
}
# Retrieval rates: CNY / GiB; Cold Archive thawing is not estimated.
RETRIEVAL = {'Standard': 0, 'IA': 0.0325, 'Archive': 0.2, 'ColdArchive': 0}

MINIMUM_DAYS = {'Standard': 0, 'IA': 30, 'Archive': 60, 'ColdArchive': 180}


def put_cost(count, storage_class):
    if storage_class == 'Standard':
        return max(count - 5_000_000, 0) / 10000 * 0.01
    return count / 10000 * 0.1


def outbound_cost(gib):
    remaining = max(gib - 5, 0)
    total = 0
    for width, price in (
        (10240 - 5, 0.75),
        (40960, 0.68),
        (102400, 0.65),
        (float('inf'), 0.60),
    ):
        used = min(remaining, width)
        total += used * price
        remaining -= used
    return total


def report(db, days=30, storage_days=30):
    since = utcnow() - datetime.timedelta(days=days)
    files = db.scalars(select(File)).all()
    storage = defaultdict(lambda: {'bytes': 0, 'billable_bytes': 0, 'files': 0})
    for file in files:
        item = storage[file.storage_class]
        item['bytes'] += file.size_bytes
        item['billable_bytes'] += (
            file.size_bytes
            if file.storage_class == 'Standard'
            else max(file.size_bytes, 65536)
        )
        item['files'] += 1
    capacity = sum(file.size_bytes for file in files)
    condition = AccessLog.accessed_at >= since
    bytes_read = case((AccessLog.method == 'GET', File.size_bytes), else_=0)
    local_time = (
        func.timezone('Asia/Shanghai', AccessLog.accessed_at)
        if db.bind.dialect.name == 'postgresql'
        else func.datetime(AccessLog.accessed_at, '+8 hours')
    )
    month = func.substr(cast(local_time, String), 1, 7)
    groups = db.execute(
        select(
            month,
            AccessLog.storage_class,
            func.count(),
            func.sum(bytes_read),
        )
        .join(File, AccessLog.file_id == File.id)
        .where(condition)
        .group_by(
            month,
            AccessLog.storage_class,
        )
    ).all()
    # PostgreSQL SUM(bigint) returns numeric (Decimal).
    groups = [
        (period, storage_class, count, int(size))
        for period, storage_class, count, size in groups
    ]
    get_bytes = sum(row[3] for row in groups)
    retrieval = sum(row[3] / GIB * RETRIEVAL.get(row[1], 0) for row in groups)
    months = defaultdict(int)
    request_fee = 0
    for period, storage_class, count, size in groups:
        months[period] += size
        request_fee += (
            max(count - 20_000_000, 0) / 10000 * 0.01
            if storage_class == 'Standard'
            else count / 10000 * 0.07
        )
    day = func.date(local_time)
    trend = db.execute(
        select(day, func.count(), func.sum(bytes_read))
        .join(
            File,
            AccessLog.file_id == File.id,
        )
        .where(condition)
        .group_by(day)
        .order_by(day)
    ).all()
    popular = db.execute(
        select(Issue.date, func.count())
        .select_from(AccessLog)
        .join(File, AccessLog.file_id == File.id)
        .join(
            Issue,
            File.issue_id == Issue.id,
        )
        .where(condition)
        .group_by(Issue.date)
        .order_by(func.count().desc())
        .limit(10)
    ).all()
    browser = case(
        (AccessLog.user_agent.contains('Edg/'), 'Edge'),
        (AccessLog.user_agent.contains('Firefox/'), 'Firefox'),
        (AccessLog.user_agent.contains('Chrome/'), 'Chrome'),
        (AccessLog.user_agent.contains('Safari/'), 'Safari'),
        else_='其他',
    )
    browsers = db.execute(
        select(browser, func.count())
        .where(
            condition,
        )
        .group_by(browser)
    ).all()
    users = (
        db.scalar(
            select(func.count(func.distinct(AccessLog.user_id))).where(
                condition
            )
        )
        or 0
    )
    issue_count = db.scalar(select(func.count(Issue.id))) or 0
    first_date = db.scalar(select(func.min(Issue.date)))
    last_date = db.scalar(select(func.max(Issue.date)))
    run_counts = dict(
        db.execute(select(Run.status, func.count()).group_by(Run.status)).all()
    )
    month_storage = sum(
        (
            max(item['billable_bytes'] / GIB - 5, 0)
            if name == 'Standard'
            else item['billable_bytes'] / GIB
        )
        * STORAGE.get(name, 0)
        for name, item in storage.items()
    )
    standard = storage.get('Standard', {}).get('billable_bytes', 0) / GIB
    covered = min(max(standard - 5, 0), STANDARD_PACKAGE_GB)
    package_monthly = STANDARD_PACKAGE_YEARLY_PRICE / 12
    with_package = (
        month_storage - covered * STORAGE['Standard'] + package_monthly
    )
    growth = capacity / GIB / issue_count * 365 if issue_count else 0
    projections = [
        {'years': year, 'gib': capacity / GIB + growth * year}
        for year in (1, 3, 5)
    ]
    comparisons = [
        {
            'storage_class': name,
            'capacity_cost': sum(
                file.size_bytes
                if name == 'Standard'
                else max(file.size_bytes, 65536)
                for file in files
            )
            / GIB
            * price,
            'minimum_days': MINIMUM_DAYS[name],
            'put_cost': put_cost(len(files), name),
        }
        for name, price in STORAGE.items()
    ]
    for item in comparisons:
        item['minimum_capacity_cost'] = (
            item['capacity_cost'] * item['minimum_days'] / 30
        )
        item['early_delete_cost'] = (
            item['capacity_cost']
            * max(item['minimum_days'] - storage_days, 0)
            / 30
        )
    recent = []
    for issue in db.scalars(
        select(Issue).order_by(Issue.date.desc()).limit(10)
    ):
        inventory = file_inventory(db, issue)
        recent.append(
            {
                'date': str(issue.date),
                'page_count': issue.page_count,
                'complete': inventory['complete'],
                'missing': inventory['missing'],
                'images_enabled': inventory['images_enabled'],
            }
        )
    return {
        'issues': issue_count,
        'recent_issues': recent,
        'storage_days': storage_days,
        'files': len(files),
        'capacity_bytes': capacity,
        'users': db.scalar(select(func.count(User.id))) or 0,
        'subscribers': db.scalar(
            select(func.count(User.id)).where(
                User.is_active.is_(True),
                User.email_subscribed.is_(True),
                User.email_verified_at.is_not(None),
            )
        )
        or 0,
        'first_date': first_date,
        'last_date': last_date,
        'runs': run_counts,
        'requests': sum(row[2] for row in groups),
        'logged_in_visitors': users,
        'get_bytes_estimate': get_bytes,
        'storage': [
            {'storage_class': name, **item} for name, item in storage.items()
        ],
        'trend': [
            {'date': str(date), 'requests': count, 'get_bytes': size}
            for date, count, size in trend
        ],
        'popular': [
            {'date': str(date), 'requests': count} for date, count in popular
        ],
        'browsers': [
            {'browser': name, 'requests': count} for name, count in browsers
        ],
        'projections': projections,
        'storage_comparisons': comparisons,
        'cost_estimate': {
            'currency': 'CNY',
            'capacity_per_month': round(month_storage, 4),
            'capacity_with_package_per_month': round(with_package, 4),
            'standard_package_gb': STANDARD_PACKAGE_GB,
            'standard_package_price_per_year': STANDARD_PACKAGE_YEARLY_PRICE,
            'package_purchase_per_month': round(package_monthly, 4),
            'retrieval_in_period': round(retrieval, 4),
            'requests_in_period': round(request_fee, 4),
            'outbound_in_period': round(
                sum(outbound_cost(size / GIB) for size in months.values()), 4
            ),
            'double_access_outbound': round(
                sum(outbound_cost(size * 2 / GIB) for size in months.values()),
                4,
            ),
        },
        'days': days,
        'limitations': [
            '费用为香港 LRS 目录价估算，未接入实际账单和 Cloudflare 回源流量。',
            'GET 按完整文件大小估算，HEAD 不计读取量；'
            '直接 CDN 访问不在日志中。',
            '免费额度按完整可用估算，其他账号用量未知。'
            '资源包方案按持续持有 40 GB 年包估算，不代表实际账单或有效期。',
            '存储比较假设全部文件新存入所选类型，按 30 天折算月价；'
            '提前删除费用是场景估算，不代表历史账单。',
            '全量上传 PUT 按每文件一次、同一月计算；未计重试、'
            '分片、ACL、列举和生命周期转换请求。',
            '冷归档不支持直接读取，解冻费及请求费未估算；'
            '未接入 OSS 实际请求和归档解冻记录。',
            '容量预测假设每日一期，按现有每期平均文件大小推算。',
        ],
    }
