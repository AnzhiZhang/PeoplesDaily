import datetime
import math
from collections import Counter, defaultdict
from statistics import median
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from sqlalchemy import String, case, cast, func, select

from backend.db.models import (
    AccessLog,
    Article,
    Digest,
    File,
    Images,
    Issue,
    Page,
    Publication,
    Run,
    RunStep,
    User,
)
from backend.db.session import utcnow

from .integrity import file_inventory

# China Hong Kong LRS, CNY; verified 2026-12-25.
# https://www.aliyun.com/price/detail/oss
GIB = 1024**3
SHANGHAI = ZoneInfo('Asia/Shanghai')
STORAGE = {
    'Standard': 0.136,
    'IA': 0.07,
    'Archive': 0.031,
    'ColdArchive': 0.014,
}
RETRIEVAL = {'Standard': 0, 'IA': 0.0325, 'Archive': 0.2}
MINIMUM_DAYS = {'Standard': 0, 'IA': 30, 'Archive': 60, 'ColdArchive': 180}
ACTIVE = ('queued', 'running', 'retry_wait')


def put_cost(count, storage_class):
    return count / 10000 * (0.01 if storage_class == 'Standard' else 0.1)


def outbound_cost(gib, free_gib=0):
    total = 0
    # Free allowances consume the first pricing tier, not a separate tier.
    used = 0
    for width, price in ((10240, 0.75), (40960, 0.68), (float('inf'), 0.60)):
        part = min(max(gib - used, 0), width)
        free = min(max(free_gib - used, 0), part)
        total += (part - free) * price
        used += width
    return total


def local_time(db, column):
    if db.bind.dialect.name == 'postgresql':
        return func.timezone('Asia/Shanghai', column)
    return func.datetime(column, '+8 hours')


def duration(start, finish):
    if start is None or finish is None:
        return None
    value = (finish - start).total_seconds()
    return value if value >= 0 else None


def timing(values):
    values = sorted(value for value in values if value is not None)
    return {
        'samples': len(values),
        'average_seconds': round(sum(values) / len(values), 2)
        if values
        else None,
        'median_seconds': round(median(values), 2) if values else None,
        'p95_seconds': round(values[math.ceil(len(values) * 0.95) - 1], 2)
        if values
        else None,
    }


def access_report(db, since, until, dates, free_outbound_gb):
    condition = (AccessLog.accessed_at >= since, AccessLog.accessed_at < until)
    get = AccessLog.method == 'GET'
    bytes_read = case((get, File.size_bytes), else_=0)
    month = func.substr(
        cast(local_time(db, AccessLog.accessed_at), String), 1, 7
    )
    groups = db.execute(
        select(
            month, AccessLog.storage_class, func.count(), func.sum(bytes_read)
        )
        .join(File, AccessLog.file_id == File.id)
        .where(*condition)
        .group_by(month, AccessLog.storage_class)
    ).all()
    # PostgreSQL SUM(bigint) returns Decimal; normalize byte counts once.
    groups = [
        (period, kind, count, int(size or 0))
        for period, kind, count, size in groups
    ]
    monthly = defaultdict(
        lambda: {
            'get_bytes': 0,
            'requests': 0,
            'retrieval_cost': 0,
            'request_cost': 0,
        }
    )
    unpriced = 0
    for period, kind, count, size in groups:
        item = monthly[period]
        item['get_bytes'] += size
        item['requests'] += count
        item['request_cost'] += (
            count / 10000 * (0.01 if kind == 'Standard' else 0.07)
        )
        if kind in RETRIEVAL:
            item['retrieval_cost'] += size / GIB * RETRIEVAL[kind]
        else:
            unpriced += size
    for period, item in monthly.items():
        item['month'] = period
        item['outbound_cost'] = outbound_cost(
            item['get_bytes'] / GIB, free_outbound_gb
        )
        for name in ('retrieval_cost', 'request_cost', 'outbound_cost'):
            item[name] = round(item[name], 6)
    day = func.date(local_time(db, AccessLog.accessed_at))
    rows = db.execute(
        select(
            day,
            func.count(),
            func.sum(case((get, 1), else_=0)),
            func.sum(bytes_read),
            func.count(
                func.distinct(case((get, cast(AccessLog.ip_address, String))))
            ),
        )
        .join(File, AccessLog.file_id == File.id)
        .where(*condition)
        .group_by(day)
        .order_by(day)
    ).all()
    daily = {str(row[0]): row for row in rows}
    trend = []
    for date in dates:
        row = daily.get(str(date))
        trend.append(
            {
                'date': str(date),
                'requests': row[1] if row else 0,
                'views': int(row[2] or 0) if row else 0,
                'get_bytes': int(row[3] or 0) if row else 0,
                'unique_ips': row[4] if row else 0,
            }
        )
    visitors = db.execute(
        select(
            func.count(func.distinct(AccessLog.user_id)),
            func.count(func.distinct(cast(AccessLog.ip_address, String))),
        ).where(*condition, get)
    ).one()
    popular = db.execute(
        select(Issue.date, func.count(), func.sum(File.size_bytes))
        .select_from(AccessLog)
        .join(File, AccessLog.file_id == File.id)
        .join(Issue, File.issue_id == Issue.id)
        .where(*condition, get)
        .group_by(Issue.date)
        .order_by(func.count().desc())
        .limit(8)
    ).all()
    browser = case(
        (AccessLog.user_agent.contains('Edg/'), 'Edge'),
        (AccessLog.user_agent.contains('Firefox/'), 'Firefox'),
        (AccessLog.user_agent.contains('Chrome/'), 'Chrome'),
        (AccessLog.user_agent.contains('Safari/'), 'Safari'),
        else_='其他',
    )
    browsers = db.execute(
        select(browser, func.count()).where(*condition, get).group_by(browser)
    ).all()
    readers = db.execute(
        select(User.email, User.nickname, func.count())
        .select_from(AccessLog)
        .outerjoin(User, AccessLog.user_id == User.id)
        .where(*condition, get)
        .group_by(User.email, User.nickname)
        .order_by(func.count().desc())
        .limit(6)
    ).all()
    file_type = case(
        (File.object_key.endswith('.pdf'), 'PDF'),
        (File.object_key.endswith('.zip'), 'ZIP'),
        else_='图片',
    )
    types = db.execute(
        select(file_type, func.count(), func.sum(File.size_bytes))
        .select_from(AccessLog)
        .join(File, AccessLog.file_id == File.id)
        .where(*condition, get)
        .group_by(file_type)
    ).all()
    return {
        'requests': sum(row[2] for row in groups),
        'file_views': sum(row['views'] for row in trend),
        'head_requests': sum(row['requests'] - row['views'] for row in trend),
        'logged_in_visitors': visitors[0],
        'unique_ips': visitors[1],
        'get_bytes_estimate': sum(row[3] for row in groups),
        'unpriced_get_bytes': unpriced,
        'trend': trend,
        'popular': [
            {'date': str(date), 'requests': count, 'get_bytes': int(size or 0)}
            for date, count, size in popular
        ],
        'browsers': [
            {'browser': name, 'requests': count} for name, count in browsers
        ],
        'readers': [
            {'email': email, 'nickname': nickname, 'requests': count}
            for email, nickname, count in readers
        ],
        'access_types': [
            {'type': name, 'requests': count, 'get_bytes': int(size or 0)}
            for name, count, size in types
        ],
        'access_months': [monthly[key] for key in sorted(monthly)],
    }


def execution_report(db, since, until, dates):
    runs = db.scalars(
        select(Run)
        .where(Run.created_at >= since, Run.created_at < until)
        .order_by(Run.id.desc())
    ).all()
    counts = Counter(run.status for run in runs)
    active = dict(
        db.execute(
            select(Run.status, func.count())
            .where(Run.status.in_(ACTIVE))
            .group_by(Run.status)
        ).all()
    )
    steps = db.execute(
        select(
            RunStep.name,
            RunStep.status,
            RunStep.started_at,
            RunStep.finished_at,
            Run.date,
            Run.id,
            RunStep.attempt,
        )
        .join(Run, RunStep.run_id == Run.id)
        .where(RunStep.started_at >= since, RunStep.started_at < until)
    ).all()
    step_times = defaultdict(list)
    failures = Counter()
    latest_download = None
    for name, status, start, finish, date, run_id, attempt in steps:
        if status == 'completed':
            step_times[name].append(duration(start, finish))
            if (
                name == 'download'
                and finish is not None
                and (
                    latest_download is None
                    or finish > latest_download['finished_at']
                )
            ):
                latest_download = {
                    'date': str(date),
                    'run_id': run_id,
                    'started_at': start,
                    'finished_at': finish,
                    'seconds': duration(start, finish),
                }
        elif status == 'failed':
            failures[name] += 1
    daily = {
        str(date): {
            'date': str(date),
            'completed': 0,
            'failed': 0,
            'other': 0,
            'samples': [],
        }
        for date in dates
    }
    for run in runs:
        timestamp = run.created_at
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=datetime.UTC)
        row = daily[str(timestamp.astimezone(SHANGHAI).date())]
        row[
            run.status if run.status in ('completed', 'failed') else 'other'
        ] += 1
        if run.status == 'completed':
            row['samples'].append(duration(run.started_at, run.finished_at))
    for row in daily.values():
        row['average_seconds'] = timing(row.pop('samples'))['average_seconds']
    terminal = counts['completed'] + counts['failed']
    return {
        'runs': dict(counts),
        'active_runs': active,
        'execution': {
            'total': len(runs),
            'completed': counts['completed'],
            'failed': counts['failed'],
            'retried': sum(r.attempts > 1 for r in runs),
            'success_rate': round(counts['completed'] / terminal * 100, 2)
            if terminal
            else None,
            'triggers': dict(Counter(r.trigger_type for r in runs)),
            **timing(
                duration(r.started_at, r.finished_at)
                for r in runs
                if r.status == 'completed'
            ),
            'latest_download': latest_download,
            'steps': [
                {
                    'name': name,
                    'failed': failures[name],
                    **timing(step_times[name]),
                }
                for name in sorted(step_times.keys() | failures.keys())
            ],
            'trend': list(daily.values()),
            'recent': [
                {
                    'id': r.id,
                    'date': str(r.date),
                    'status': r.status,
                    'trigger_type': r.trigger_type,
                    'attempts': r.attempts,
                    'started_at': r.started_at,
                    'finished_at': r.finished_at,
                    'seconds': duration(r.started_at, r.finished_at),
                    'error': r.error,
                }
                for r in runs[:6]
            ],
        },
    }


def report(
    db,
    days=30,
    storage_days=30,
    package_gb=0,
    package_yearly_price=0,
    free_standard_gb=0,
    free_outbound_gb=0,
):
    now = utcnow()
    today = now.astimezone(SHANGHAI).date()
    dates = [
        today - datetime.timedelta(days=offset)
        for offset in range(days - 1, -1, -1)
    ]
    since = datetime.datetime.combine(
        dates[0], datetime.time(), SHANGHAI
    ).astimezone(datetime.UTC)
    until = datetime.datetime.combine(
        today + datetime.timedelta(days=1), datetime.time(), SHANGHAI
    ).astimezone(datetime.UTC)
    files = db.scalars(select(File)).all()
    issues = db.scalars(select(Issue).order_by(Issue.date)).all()
    images = {row.issue_id: row for row in db.scalars(select(Images))}
    issue_by_id = {row.id: row for row in issues}
    file_by_issue = defaultdict(dict)
    issue_bytes = Counter()
    issue_files = Counter()
    storage = defaultdict(lambda: {'bytes': 0, 'billable_bytes': 0, 'files': 0})
    types = defaultdict(lambda: {'bytes': 0, 'files': 0})
    for file in files:
        file_by_issue[file.issue_id][file.id] = file
        item = storage[file.storage_class]
        item['bytes'] += file.size_bytes
        item['billable_bytes'] += (
            file.size_bytes
            if file.storage_class == 'Standard'
            else max(file.size_bytes, 65536)
        )
        item['files'] += 1
        date = issue_by_id[file.issue_id].date
        issue_bytes[date] += file.size_bytes
        issue_files[date] += 1
        kind = (
            'PDF'
            if file.object_key.endswith('.pdf')
            else ('ZIP' if file.object_key.endswith('.zip') else '图片')
        )
        types[kind]['bytes'] += file.size_bytes
        types[kind]['files'] += 1
    access = access_report(db, since, until, dates, free_outbound_gb)
    executions = execution_report(db, since, until, dates)
    monthly = access['access_months']
    capacity = sum(row.size_bytes for row in files)
    standard = storage.get('Standard', {}).get('billable_bytes', 0) / GIB
    free = min(standard, free_standard_gb)
    covered = min(max(standard - free, 0), package_gb)
    package_monthly = package_yearly_price / 12 if package_gb else 0
    storage_rows = []
    for name, item in sorted(storage.items()):
        billable = item['billable_bytes'] / GIB
        base = billable * STORAGE.get(name, 0)
        discounted = max(billable - free, 0) if name == 'Standard' else billable
        net = max(discounted - covered, 0) if name == 'Standard' else discounted
        storage_rows.append(
            {
                'storage_class': name,
                **item,
                'unit_price': STORAGE.get(name),
                'capacity_cost': round(base, 6),
                'after_free_cost': round(discounted * STORAGE.get(name, 0), 6),
                'after_package_cost': round(net * STORAGE.get(name, 0), 6),
            }
        )
    month_storage = sum(row['after_free_cost'] for row in storage_rows)
    with_package = (
        month_storage - covered * STORAGE['Standard'] + package_monthly
    )
    running = sum(size for date, size in issue_bytes.items() if date < dates[0])
    storage_trend = []
    for date in dates:
        running += issue_bytes[date]
        storage_trend.append(
            {
                'date': str(date),
                'capacity_bytes': running,
                'added_bytes': issue_bytes[date],
                'files': issue_files[date],
            }
        )
    recent_dates = [
        issue.date for issue in issues if dates[0] <= issue.date <= today
    ]
    growth = (
        sum(issue_bytes[date] for date in recent_dates) / len(recent_dates)
        if recent_dates
        else 0
    )
    years = []
    for year in sorted({issue.date.year for issue in issues}):
        rows = [issue for issue in issues if issue.date.year == year]
        years.append(
            {
                'year': str(year),
                'issues': len(rows),
                'pages': sum(issue.page_count for issue in rows),
                'bytes': sum(issue_bytes[issue.date] for issue in rows),
            }
        )
    totals = db.execute(
        select(
            select(func.count(Page.id)).scalar_subquery(),
            select(func.count(Article.id)).scalar_subquery(),
            select(func.count(Digest.id)).scalar_subquery(),
            select(func.count(User.id)).scalar_subquery(),
            select(func.count(User.id))
            .where(
                User.is_active.is_(True),
                User.email_subscribed.is_(True),
                User.email_verified_at.is_not(None),
            )
            .scalar_subquery(),
        )
    ).one()
    publications = db.scalars(
        select(Publication)
        .join(Issue)
        .where(Issue.date >= dates[0], Issue.date <= today)
    ).all()
    channels = {name: Counter() for name in ('email', 'telegram', 'x')}
    recipient_counts = Counter()
    last_sent = {}
    delivery_daily = {str(date): Counter() for date in dates}
    for publication in publications:
        channels.setdefault(publication.channel, Counter())[
            publication.status
        ] += 1
        if publication.status == 'sent':
            if publication.sent_at is not None:
                previous = last_sent.get(publication.channel)
                if previous is None or publication.sent_at > previous:
                    last_sent[publication.channel] = publication.sent_at
            date = issue_by_id[publication.issue_id].date
            delivery_daily[str(date)][publication.channel] += 1
        if publication.channel == 'email':
            for recipient in publication.results.get('recipients', {}).values():
                recipient_counts[recipient.get('status', 'unknown')] += 1
    delivery = []
    for channel, counts in channels.items():
        total = sum(counts.values())
        delivery.append(
            {
                'channel': channel,
                'total': total,
                'sent': counts['sent'],
                'failed': counts['failed'],
                'unknown': counts['unknown'],
                'pending': sum(counts[name] for name in ('pending', 'sending')),
                'last_sent_at': last_sent.get(channel),
                'success_rate': round(counts['sent'] / total * 100, 2)
                if total
                else None,
            }
        )
    recent = []
    latest = list(reversed(issues[-8:]))
    states = defaultdict(dict)
    for issue_id, channel, status in db.execute(
        select(
            Publication.issue_id, Publication.channel, Publication.status
        ).where(Publication.issue_id.in_([issue.id for issue in latest]))
    ):
        states[issue_id][channel] = status
    for issue in latest:
        inventory = file_inventory(
            db, issue, file_by_issue[issue.id], images.get(issue.id)
        )
        recent.append(
            {
                'date': str(issue.date),
                'page_count': issue.page_count,
                'complete': inventory['complete'],
                'missing': inventory['missing'],
                'images_enabled': inventory['images_enabled'],
                'bytes': issue_bytes[issue.date],
                'publications': states[issue.id],
            }
        )
    comparisons = []
    for name, price in STORAGE.items():
        cost = (
            sum(
                row.size_bytes
                if name == 'Standard'
                else max(row.size_bytes, 65536)
                for row in files
            )
            / GIB
            * price
        )
        comparisons.append(
            {
                'storage_class': name,
                'capacity_cost': cost,
                'minimum_days': MINIMUM_DAYS[name],
                'put_cost': put_cost(len(files), name),
                'minimum_capacity_cost': cost * MINIMUM_DAYS[name] / 30,
                'early_delete_cost': cost
                * max(MINIMUM_DAYS[name] - storage_days, 0)
                / 30,
            }
        )
    return {
        'generated_at': now,
        'period_start': dates[0],
        'period_end': today,
        'timezone': 'Asia/Shanghai',
        'days': days,
        'storage_days': storage_days,
        'issues': len(issues),
        'pages': totals[0],
        'articles': totals[1],
        'digests': totals[2],
        'images': len(images),
        'users': totals[3],
        'subscribers': totals[4],
        'files': len(files),
        'capacity_bytes': capacity,
        'first_date': issues[0].date if issues else None,
        'last_date': issues[-1].date if issues else None,
        'recent_issues': recent,
        'storage': storage_rows,
        'file_types': [{'type': name, **item} for name, item in types.items()],
        'storage_trend': storage_trend,
        'years': years,
        'period_issues': len(recent_dates),
        'period_added_bytes': sum(issue_bytes[date] for date in recent_dates),
        'daily_growth_bytes': growth,
        'growth_samples': len(recent_dates),
        'projections': [
            {'years': year, 'gib': capacity / GIB + growth / GIB * 365 * year}
            for year in (1, 3, 5)
        ],
        'delivery': delivery,
        'email_recipients': dict(recipient_counts),
        'delivery_trend': [
            {'date': date, **{name: counts[name] for name in channels}}
            for date, counts in delivery_daily.items()
        ],
        'storage_comparisons': comparisons,
        **access,
        **executions,
        'cost_estimate': {
            'currency': 'CNY',
            'capacity_per_month': round(month_storage, 4),
            'capacity_with_package_per_month': round(with_package, 4),
            'standard_package_gb': package_gb,
            'standard_package_price_per_year': package_yearly_price,
            'free_standard_gb': free_standard_gb,
            'free_outbound_gb': free_outbound_gb,
            'package_purchase_per_month': round(package_monthly, 4),
            'package_covered_gib': covered,
            'package_unused_gib': max(package_gb - covered, 0),
            'package_usage_percent': covered / package_gb * 100
            if package_gb
            else None,
            'package_capacity_saved_per_month': round(
                covered * STORAGE['Standard'], 4
            ),
            'package_remaining_days': math.floor(
                max(package_gb + free - standard, 0) * GIB / growth
            )
            if growth and package_gb
            else None,
            'retrieval_in_period': round(
                sum(row['retrieval_cost'] for row in monthly), 6
            ),
            'requests_in_period': round(
                sum(row['request_cost'] for row in monthly), 6
            ),
            'outbound_in_period': round(
                sum(row['outbound_cost'] for row in monthly), 6
            ),
            'double_access_outbound': round(
                sum(
                    outbound_cost(row['get_bytes'] * 2 / GIB, free_outbound_gb)
                    for row in monthly
                ),
                6,
            ),
        },
    }
