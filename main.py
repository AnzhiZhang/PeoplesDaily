import sys
import datetime
import threading
from concurrent.futures import Future, ThreadPoolExecutor, wait

from apscheduler.schedulers.background import BackgroundScheduler
from func_timeout import func_timeout, FunctionTimedOut

from src.config import Config
from src.digest import generate_digest
from src.exceptions import NoPagesFoundError
from src.generate_images import generate_images
from src.logger import Logger
from src.peoples_daily import TodayPeopleDaily
from src.send_email import send_email
from src.send_telegram import send_telegram
from src.send_x import send_x
from src.upload_to_oss import upload_images_to_oss, upload_to_oss

logger = Logger("People's Daily")
executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="peoplesdaily")


def run_after(
        task,
        config: Config,
        today_peoples_daily: TodayPeopleDaily,
        *dependencies: Future | None,
        required: bool = True
):
    # propagate dependency failures before running the task
    for dependency in dependencies:
        if dependency is not None:
            try:
                dependency.result()
            except Exception:
                if required:
                    raise
    return task(config, today_peoples_daily)


def daily_task(
        config: Config,
        date: datetime.date = None,
        retry: bool = False
) -> TodayPeopleDaily | None:
    # schedule retry only once per run
    retry_lock = threading.Lock()
    retry_scheduled = False

    # schedule retry
    def schedule_retry() -> None:
        # skip if already scheduled
        nonlocal retry_scheduled
        with retry_lock:
            if retry_scheduled:
                return
            retry_scheduled = True

        # start retry timer
        logger.warning(f"retry in 30 minutes...")
        thread = threading.Timer(
            60 * 30,
            daily_task,
            args=(config,),
            kwargs={
                'date': datetime.date.fromisoformat(
                    today_peoples_daily.data.date
                ),
                'retry': retry
            }
        )
        thread.name = f"retry-{today_peoples_daily.data.date}"
        thread.start()

    # init today peoples daily
    today_peoples_daily = TodayPeopleDaily(logger, date)
    tasks = []
    channels = []
    digest = None
    images = None
    oss = None

    # main task
    try:
        # get today peoples daily
        logger.info(
            f"Getting People's Daily for {today_peoples_daily.data.date}..."
        )
        func_timeout(60 * 10, today_peoples_daily.get_today_peoples_daily)

        # generate digest
        if config.digest.enabled:
            digest = executor.submit(
                generate_digest, config, today_peoples_daily
            )
            tasks.append(digest)
            channels.append('Digest')

        # generate images
        if config.images.enabled:
            images = executor.submit(
                run_after, generate_images, config, today_peoples_daily, digest
            )
            tasks.append(images)
            channels.append('Images')

        # upload to oss
        if config.oss.enabled:
            oss = executor.submit(upload_to_oss, config, today_peoples_daily)
            tasks.append(oss)
            channels.append('OSS')

        # upload images to oss after image generation
        if config.oss.enabled and config.images.enabled:
            tasks.append(executor.submit(
                run_after, upload_images_to_oss,
                config, today_peoples_daily, images
            ))
            channels.append('OSS images')

        # send email after oss upload
        if config.email.enabled:
            tasks.append(executor.submit(
                run_after, send_email, config, today_peoples_daily, oss,
                required=False
            ))
            channels.append('Email')

        # send telegram after image generation
        if config.telegram.enabled:
            tasks.append(executor.submit(
                run_after, send_telegram, config, today_peoples_daily, images,
                required=False
            ))
            channels.append('Telegram')

        # send x after image generation
        if config.x.enabled:
            tasks.append(executor.submit(
                run_after, send_x, config, today_peoples_daily, images,
                required=False
            ))
            channels.append('X')

        # report each branch independently
        wait(tasks)
        failed = False
        for channel, task in zip(channels, tasks):
            try:
                task.result()
            except Exception as error:
                failed = True
                logger.exception(
                    f'{channel} failed for {today_peoples_daily.data.date}: '
                    f'{error}'
                )
        if failed and retry:
            schedule_retry()

        # return
        return today_peoples_daily
    except NoPagesFoundError:
        logger.warning(f"No pages found for {today_peoples_daily.data.date}")
        if retry:
            schedule_retry()
        return None
    except FunctionTimedOut:
        logger.warning(f"Timed out for {today_peoples_daily.data.date}")
        if retry:
            schedule_retry()
        return None
    except Exception as e:
        logger.exception(f"Download or task setup failed: {e}")
        if retry:
            schedule_retry()
        return None
    finally:
        # save progress after all workers finish, including failed runs
        wait(tasks)
        if today_peoples_daily.status.downloaded:
            try:
                today_peoples_daily.save()
            except Exception as error:
                logger.exception(f'Saving daily progress failed: {error}')
                if retry:
                    schedule_retry()


def main_once(config: Config, date: datetime.date) -> None:
    # run task
    daily_task(config, date)


def main_cron(config: Config) -> None:
    # build scheduler
    scheduler = BackgroundScheduler(timezone=datetime.UTC)

    # Beijing time is UTC+8
    scheduler.add_job(
        daily_task,
        'cron',
        hour='22',
        minute='0',
        args=(config,),
        kwargs={'retry': True},
        misfire_grace_time=15 * 60,
        coalesce=True,
        max_instances=1
    )

    # start scheduler
    scheduler.start()

    # command line
    logger.info(
        'Enter "exit" to exit, '
        '"get YYYY-MM-DD" to get People\'s Daily of the day'
    )
    while True:
        text = input()
        if text == 'exit':
            scheduler.shutdown()
            break
        elif text == 'threads':
            logger.info(f'Totally {len(threading.enumerate())} threads:')
            for thread in threading.enumerate():
                logger.info(f'  - {thread.name}: {thread}')
        elif text.startswith('get '):
            date = datetime.date.fromisoformat(text[4:])
            daily_task(config, date=date)


def main():
    # load config
    config = Config.load()
    logger.set_debug(config.debug)
    config.log(logger)

    # run
    if config.cron_enabled:
        main_cron(config)
    else:
        # read date from command line, format in YYYY-MM-DD
        # use today if not provided
        date_str = sys.argv[1] if len(sys.argv) > 1 else None
        date = datetime.date.fromisoformat(date_str) if date_str else None

        # run once
        main_once(config, date=date)


if __name__ == '__main__':
    main()
