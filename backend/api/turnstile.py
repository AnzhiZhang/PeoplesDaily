import logging
from urllib.parse import urlsplit

import requests
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class Challenge(BaseModel):
    turnstile_token: str = Field(default='', max_length=2048)


def verify_turnstile(request: Request, token: str, action: str) -> None:
    config = request.app.state.turnstile
    if not config.site_key:
        return
    if not token:
        raise HTTPException(400, '请先完成人机验证')
    try:
        response = requests.post(
            'https://challenges.cloudflare.com/turnstile/v0/siteverify',
            data={'secret': config.secret_key, 'response': token},
            timeout=(5, 10),
        )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError('Invalid verification response')
    except (requests.RequestException, ValueError) as error:
        logger.warning('Turnstile %s failed: %s', action, type(error).__name__)
        raise HTTPException(503, '人机验证服务暂时不可用，请稍后重试') from None
    hostname = urlsplit(request.app.state.public_url).hostname
    if (
        result.get('success') is not True
        or result.get('hostname') != hostname
        or result.get('action') != action
    ):
        logger.info('Turnstile %s rejected', action)
        raise HTTPException(400, '人机验证未通过或已过期，请重新验证')
