"""
Term images: Bing image search and where to save the images.
"""

import datetime
import hashlib
import http.client
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

from flask import current_app

# Bing image search parameters; [LUTE] is replaced by the search text.
DEFAULT_SEARCH = "q=[LUTE]&form=HDRSC2&first=1&tsc=ImageHoverTitle"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

MAX_RESULTS = 25


def _fetch_search_page(url):
    "The page's text, and an error message ('' if none)."
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=20) as s:
            return s.read().decode("utf-8"), ""
    except urllib.error.URLError as e:
        return "", str(e.reason)
    except (OSError, ValueError, http.client.HTTPException) as e:
        return "", str(e)


def _images_from_m_attributes(content):
    images = []
    for m_data in re.findall(r' m="({.*?})"', content):
        try:
            data = json.loads(m_data.replace("&quot;", '"'))
        except ValueError:
            continue
        murl = data.get("murl", "") if isinstance(data, dict) else ""
        if isinstance(murl, str) and murl.startswith("http"):
            images.append({"html": '<img src="' + murl + '">', "src": murl})
    return images


def _images_from_img_tags(content):
    def is_search_img(img):
        if 'src="/' in img:
            return False
        normalized = img.replace("data-src=", "src=")
        return bool(re.search(r'src="https?://', normalized))

    def build_struct(image):
        src = "missing"
        normalized_source = image.replace("data-src=", "src=")
        m = re.search(r'src="(.*?)"', normalized_source)
        if m:
            src = m.group(1)
        return {"html": image, "src": src}

    raw_images = list(re.findall(r"(<img .*?>)", content, re.I))
    return [build_struct(i) for i in raw_images if is_search_img(i)]


def search_bing_images(text, searchstring=DEFAULT_SEARCH):
    """
    Bing image search results for text, and an error message ('' if none).

    Each image is {"html": an <img> tag, "src": its url}.  Without
    results when the NO_BING_IMAGES environment variable is set, as
    searching slows the acceptance tests.
    """
    if "NO_BING_IMAGES" in os.environ:
        return [], ""

    search = urllib.parse.quote(text)
    params = searchstring.replace("[LUTE]", search)
    params = params.replace("###", search)  # TODO remove_old_###_placeholder: remove
    url = "https://www.bing.com/images/async?" + params + "&first=1&count=35&mmasync=1"

    content, error_message = _fetch_search_page(url)
    images = _images_from_m_attributes(content) or _images_from_img_tags(content)
    # Reduce image load count so we don't kill subpage loading.
    # Also bing seems to throttle images if the count is higher (??).
    return images[:MAX_RESULTS], error_message


def new_image_path(language_id, text, ext="jpeg"):
    """
    (directory, filename) for a new image of a term in the language.

    The directory is made if needed.
    """
    image_dir = os.path.join(current_app.env_config.userimagespath, str(language_id))
    os.makedirs(image_dir, exist_ok=True)
    now = datetime.datetime.now()
    timestamp = now.strftime("%Y%m%d_%H%M%S%f")[:-3]
    hash_part = hashlib.md5(text.encode()).hexdigest()[:8]
    return image_dir, f"{timestamp}_{hash_part}.{ext}"
