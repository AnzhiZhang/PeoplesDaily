import os
import smtplib
import ssl
from copy import deepcopy
from email.headerregistry import Address
from email.message import EmailMessage
from pathlib import Path

import markdown2
from sqlalchemy import select

from backend.db.models import User
from backend.exceptions import UnknownDelivery


def send_mail(
    config, recipient, subject, body, attachment=None, recipient_name=None
):
    message = EmailMessage()
    message['From'] = config.sender
    message['To'] = Address(
        display_name=recipient_name or '', addr_spec=recipient
    )
    message['Subject'] = subject
    message.set_content(body)
    message.add_alternative(
        markdown2.markdown(body, safe_mode='escape'), subtype='html'
    )
    if attachment:
        path = Path(attachment)
        message.add_attachment(
            path.read_bytes(),
            maintype='application',
            subtype='pdf',
            filename=path.name,
        )
    connection = smtplib.SMTP_SSL if config.smtp_use_ssl else smtplib.SMTP
    with connection(config.smtp_server, config.smtp_port, timeout=120) as smtp:
        if not config.smtp_use_ssl:
            smtp.starttls(context=ssl.create_default_context())
        if config.smtp_user:
            smtp.login(config.smtp_user, config.smtp_password)
        smtp.send_message(message)


def send(repository, config, daily, replace=False):
    saved = repository.publication(daily.date, 'email')
    if saved['status'] == 'sent' and not replace:
        return
    results = {} if replace else saved['results']
    recipients = deepcopy(results.get('recipients', {}))
    with repository.sessions() as db:
        users = db.scalars(
            select(User).where(
                User.is_active.is_(True),
                User.email_subscribed.is_(True),
                User.email_verified_at.is_not(None),
            )
        ).all()
    errors = []
    unknown = False
    for user in users:
        key = str(user.id)
        previous = recipients.get(key, {})
        if previous.get('status') == 'sent':
            continue
        if previous.get('status') in ('sending', 'unknown'):
            unknown = True
            continue
        # Reload before each recipient to honor unsubscribe and email changes.
        with repository.sessions() as db:
            current = db.get(User, user.id)
            if (
                not current.is_active
                or not current.email_subscribed
                or current.email_verified_at is None
            ):
                continue
            address = current.email
            nickname = current.nickname
        recipients[key] = {'email': address, 'status': 'sending'}
        results = {'recipients': recipients}
        repository.save_publication(daily.date, 'email', 'sending', results)
        body = daily.data.summary
        origin = os.environ.get('SITE_ORIGIN', '').rstrip('/')
        if origin:
            body += f'\n\n[Unsubscribe]({origin}/profile/unsubscribe)'
        cdn = (config.oss.pretty_endpoint or '').rstrip('/')
        remote_pdf = repository.stored_files(daily.date).get('pdf')
        if cdn and remote_pdf:
            body = f'[在线阅读 PDF]({cdn}/{remote_pdf})\n\n' + body
        weekday = '一二三四五六日'[daily.date.weekday()]
        try:
            send_mail(
                config.email,
                address,
                f'人民日报 {daily.date:%Y年%m月%d日} 星期{weekday}',
                body,
                daily.merged_pdf_path if config.email.with_attachment else None,
                recipient_name=nickname,
            )
        except (
            smtplib.SMTPRecipientsRefused,
            smtplib.SMTPSenderRefused,
            smtplib.SMTPDataError,
            smtplib.SMTPAuthenticationError,
            smtplib.SMTPConnectError,
            smtplib.SMTPHeloError,
            smtplib.SMTPNotSupportedError,
        ):
            recipients[key]['status'] = 'failed'
            errors.append(key)
        except Exception:
            recipients[key]['status'] = 'unknown'
            unknown = True
        else:
            recipients[key]['status'] = 'sent'
        repository.save_publication(
            daily.date,
            'email',
            'unknown' if unknown else 'pending',
            results,
        )
    status = 'unknown' if unknown else 'failed' if errors else 'sent'
    repository.save_publication(
        daily.date, 'email', status, {'recipients': recipients}
    )
    if unknown:
        raise UnknownDelivery('Email outcome unknown; reconciliation required')
    if errors:
        raise RuntimeError(
            'Email rejected for recipient IDs: ' + ', '.join(errors)
        )
