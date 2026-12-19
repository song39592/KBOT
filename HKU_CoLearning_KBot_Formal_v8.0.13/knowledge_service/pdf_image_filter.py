"""Offline image triage. Per-document state only; a similarity score never drops content."""
from __future__ import annotations

from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
from math import ceil, floor


def uniform(im):
    rgb = im if im.mode == "RGB" else im.convert("RGB")
    return all(lo == hi for lo, hi in rgb.getextrema())


def pixel_key(im, *, trim_white=False):
    """No rescaling, threshold, OCR normalization or lossy hashing in the equality path."""
    from PIL import ImageChops
    if im.mode != "RGB":
        im = im.convert("RGB")
    if trim_white:
        content = ImageChops.invert(im).getbbox()
        if content:
            im = im.crop(content)
    return im.size, sha256(im.tobytes()).digest()


def _similarity_key(im):
    from PIL import Image
    small = im.convert("L").resize((17, 16), Image.Resampling.LANCZOS)
    data = small.tobytes()
    return sum((data[i] > data[i+1]) << (i//17*16 + i%17)
               for i in range(len(data)) if i%17 != 16)


class ImageIndex:
    """Return (exact alias, possible visual neighbour). Compare within one semantic kind."""
    def __init__(self):
        self.exact = {}
        self.signatures = defaultdict(list)

    def add(self, name, kind, image, *, trim_white=False):
        key = (kind, pixel_key(image, trim_white=trim_white))
        if key in self.exact:
            return self.exact[key], None
        self.exact[key] = name
        mark = _similarity_key(image)
        ratio = image.width / image.height
        history = self.signatures[kind]
        near = next((other for other, aspect, prev in reversed(history)
                     if abs(1-ratio/aspect) <= .04 and (mark ^ prev).bit_count() <= 10), None)
        history.append((name,ratio,mark))
        if len(history) > 512:
            del history[0]
        return None, near


def clipped(page, obj):
    a,b,c,d = page.cropbox
    return (max(a,obj["x0"]), max(b,obj["top"]), min(c,obj["x1"]), min(d,obj["bottom"]))


def _classify(page, number, obj, raster, index):
    """Classify a visible placement, including any text or graphics drawn over the XObject."""
    name = f"{page.page_number}.{number}"
    x,y,u,v = clipped(page,obj)
    result = dict(id=name, page=page.page_number, bbox=(x,y,u,v), route="inspect", reason="visual")
    if u <= x or v <= y:
        return dict(result, route="skip", reason="outside_crop")
    a,b,c,d = page.cropbox
    sx,sy = raster.width/(c-a),raster.height/(d-b)
    im = raster.crop((floor((x-a)*sx),floor((y-b)*sy),ceil((u-a)*sx),ceil((v-b)*sy)))
    result["size"] = im.size
    if uniform(im):
        return dict(result,route="skip",reason="uniform")
    # Only reuse a visible placement for the same underlying PDF image object.
    stream_id = getattr(obj.get("stream"),"objid",None)
    alias, near = index.add(name, ("image",stream_id if stream_id is not None else name), im)
    if alias:
        return dict(result, route="reuse", reason="same_render", alias=alias)
    if near:
        result["similar_to"] = near
    frac = (u-x)*(v-y)/((c-a)*(d-b))
    margin = (v <= b+.15*(d-b) or y >= d-.15*(d-b))
    if stream_id is not None and margin and frac <= .03:
        result["_template"] = (stream_id, tuple(round(z,2) for z in (x-a,y-b,u-a,v-b)))
    if frac >= .8:
        return dict(result,reason="page_or_background")
    chars = [g for g in page.chars if g["text"].strip() and
             x <= (g["x0"]+g["x1"])/2 <= u and y <= (g["top"]+g["bottom"])/2 <= v]
    if len(chars) >= 12:
        # Overlay text is not proof of complete coverage. Never discard a diagram based on it.
        result.update(reason="native_overlay",native_chars=len(chars))
    elif frac < .03 or min(u-x,v-y) < 36:
        result.update(reason="small_detail")
    else:
        result.update(reason="local_ocr_first")
    return result


def image_inventory(pdf):
    """Audit embedded image placements, not the separate formula/number review queue."""
    import pdfplumber
    from .pdf_ocr import _render_lock
    rows = []
    index = ImageIndex()
    with pdfplumber.open(BytesIO(pdf)) as doc:
        for page in doc.pages:
            try:
                if not page.images:
                    continue
                dpi = min(144, 72*2200/max(page.width,page.height))
                with _render_lock:
                    im = page.to_image(resolution=dpi,antialias=True).original
                for number,obj in enumerate(page.images,1):
                    rows.append(_classify(page,number,obj,im,index))
            finally:
                page.close()
    by_id = {item["id"]: item for item in rows}
    pages = defaultdict(set)
    for r in rows:
        root = by_id.get(r.get("alias"),r)
        # Template evidence requires an exactly repeated rendered crop in the same position.
        if ("_template" in root and root["bbox"] == r["bbox"]
                and root["size"] == r.get("size")):
            pages[root["id"]].add(r["page"])
    for root_id, seen in pages.items():
        if len(seen) >= 3:
            by_id[root_id].update(route="hold",reason="recurring_margin",occurrences=len(seen))
    for r in rows:
        r.pop("_template",None)
    return dict(images=rows, routes=dict(Counter(r["route"] for r in rows)),
                reasons=dict(Counter(r["reason"] for r in rows)))
