from urllib.parse import urlparse
import httpx
from django.http import HttpResponse, Http404

ALLOWED_IMAGE_HOST_SUFFIXES = ("kufar.by", "av.by", "onliner.by")


def proxy_image(request):
    """Безопасный прокси изображений только с доменов поддерживаемых площадок."""
    img_url = request.GET.get("url", "")
    parsed = urlparse(img_url)
    hostname = (parsed.hostname or "").lower()
    allowed = parsed.scheme == "https" and any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in ALLOWED_IMAGE_HOST_SUFFIXES
    )
    if not allowed:
        raise Http404("Недопустимый источник изображения")

    headers = {"User-Agent": "Mozilla/5.0 (compatible; C2CRiskAnalyzer/1.0)"}
    try:
        with httpx.Client(headers=headers, timeout=8.0, follow_redirects=False) as client:
            resp = client.get(img_url)
            content_type = resp.headers.get("Content-Type", "")
            if resp.status_code == 200 and content_type.startswith("image/") and len(resp.content) <= 8 * 1024 * 1024:
                return HttpResponse(resp.content, content_type=content_type)
    except httpx.HTTPError:
        pass
    raise Http404("Не удалось загрузить изображение")
