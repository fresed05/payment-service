from fastapi import Depends, Header, HTTPException, status


def verify_api_key(x_api_key: str = Header(..., alias="X-API-Key")) -> None:
    """Проверка статического API-ключа в заголовке X-API-Key."""
    from config import settings

    if x_api_key != settings.api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный API-ключ",
        )
