import tempfile
from pathlib import Path

from backend.config import Config
from backend.services.newspaper import DailyIssue

from .digest import generate_image_digest
from .render import ImageRenderer


def generate_images(config: Config, today_peoples_daily: DailyIssue) -> None:
    result = generate_image_digest(config, today_peoples_daily)
    output = Path(today_peoples_daily.dir_path) / 'images'
    output.mkdir(parents=True, exist_ok=True)

    # render all images before replacing the saved images
    with tempfile.TemporaryDirectory(prefix='.render-', dir=output) as temp:
        stage = Path(temp)
        renderer = ImageRenderer(
            today_peoples_daily, 3 if result.commentary else 2
        )
        names = ['01-frontpage.png', '02-highlights.png']
        renderer.frontpage(stage / names[0])
        renderer.highlights(result, stage / names[1])
        if result.commentary:
            names.append('03-commentary.png')
            renderer.commentary(result, stage / names[-1])

        # replace saved images
        for path in stage.iterdir():
            path.replace(output / path.name)
        if not result.commentary:
            (output / '03-commentary.png').unlink(missing_ok=True)

    # update image paths
    today_peoples_daily.image_paths = [output / name for name in names]

    # log
    today_peoples_daily.logger.debug(f'Images saved to {output}')
