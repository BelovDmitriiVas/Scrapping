import os

from fastapi import Header, HTTPException, status

API_KEY = os.getenv("API_KEY")
API_SECRET = os.getenv("API_SECRET")


def api_key_auth(x_api_key: str = Header(None), x_api_secret: str = Header(None)):
    if not API_KEY or not API_SECRET:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server auth configuration is missing"
        )
    if x_api_key != API_KEY or x_api_secret != API_SECRET:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API credentials"
        )
