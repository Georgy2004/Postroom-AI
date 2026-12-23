"""Optional image generator. Do not read keys until an image is requested."""

import base64
import os

import httpx
from dotenv import load_dotenv
from langchain_core.runnables import RunnableLambda

load_dotenv()


def CloudflareImageModel(*, model, base_url, api_key):
    def generate(prompt: str) -> bytes:
        response = httpx.post(
            f"{base_url}/ai/run/{model}",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"prompt": prompt},
            timeout=120,
        )
        response.raise_for_status()
        if response.content.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
            raw = response.content
        else:
            raw = base64.b64decode(response.json()["result"]["image"], validate=True)
        if not raw.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")) or len(raw) > 8_000_000:
            raise ValueError("Expected a PNG or JPEG smaller than 8 MB.")
        return raw

    return RunnableLambda(generate)


account = os.getenv("CLOUDFLARE_ACCOUNT_ID")
token = os.getenv("CLOUDFLARE_API_TOKEN")
img_model = (
    CloudflareImageModel(
        model="@cf/black-forest-labs/flux-1-schnell",
        base_url=f"https://api.cloudflare.com/client/v4/accounts/{account}",
        api_key=token,
    )
    if account and token
    else None
)

if __name__ == "__main__":
    from pathlib import Path

    if not img_model:
        raise SystemExit("Set both image credentials before this test.")
    data = img_model.invoke("A red apple on a white table")
    ext = ".png" if data.startswith(b"\x89PNG") else ".jpg"
    Path("test_image" + ext).write_bytes(data)
