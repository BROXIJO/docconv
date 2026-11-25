"""Цифровая подпись PDF сертификатом .pfx/.p12 (RSA) через pyHanko (MIT) и проверка подписей.

Подпись добавляется инкрементально (дописывается в конец файла), поэтому всё содержимое до неё
остаётся байт-в-байт тем, что подписано. Любая последующая пересборка файла подпись разрушит —
интерфейс предупреждает об этом.
"""
from __future__ import annotations

import datetime as dt
import os
import shutil
import tempfile
from pathlib import Path
from typing import Optional

FONTS_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


def _cyr_font() -> Optional[str]:
    for n in ("arial.ttf", "segoeui.ttf", "tahoma.ttf"):
        if (FONTS_DIR / n).exists():
            return str(FONTS_DIR / n)
    return None


def _load_signer(pfx: str, password: str):
    from pyhanko.sign import signers
    signer = signers.SimpleSigner.load_pkcs12(pfx, passphrase=(password or "").encode("utf-8") or None)
    if signer is None:
        raise ValueError("Не удалось открыть сертификат: неверный пароль или повреждённый файл .pfx/.p12.")
    return signer


def cert_info(pfx: str, password: str) -> dict:
    """Сведения о сертификате (для окна подписи) — без подписания."""
    s = _load_signer(pfx, password)
    c = s.signing_cert
    return {"subject": c.subject.human_friendly, "issuer": c.issuer.human_friendly,
            "not_after": c.not_valid_after.isoformat(), "not_before": c.not_valid_before.isoformat(),
            "serial": format(c.serial_number, "x"), "self_signed": c.self_signed != "no",
            "key": c.public_key.algorithm.upper()}


def sign_pdf(path: str, out: str, pfx: str, password: str, page: int = 0, rect: Optional[list] = None,
             reason: str = "", location: str = "", contact: str = "", field: str = "",
             show_text: bool = True) -> dict:
    """Подписать PDF. rect — [x0, y0, x1, y1] в пунктах от левого верхнего угла видимой страницы
    (как в редакторе); None — невидимая подпись."""
    import pymupdf
    from pyhanko import stamp
    from pyhanko.pdf_utils import text as ptext
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import fields, signers

    signer = _load_signer(pfx, password)
    name = signer.signing_cert.subject.native.get("common_name") or signer.signing_cert.subject.human_friendly
    with pymupdf.open(path) as d:
        pg = d[page]
        sigs = [(i, w) for i, p in enumerate(d) for w in (p.widgets() or []) if w.field_type == pymupdf.PDF_WIDGET_TYPE_SIGNATURE]
        existing = [w.field_name for _, w in sigs]
        box = None
        into = next(((i, w) for i, w in sigs if field and w.field_name == field), None)
        if into:
            # подпись в готовое поле формы: его рамка — рамка штампа
            pg = d[into[0]]
            wr = into[1].rect * pg.rotation_matrix if pg.rotation else into[1].rect
            rect = list(wr.normalize())
            page = into[0]
            mb = pg.mediabox
            r = into[1].rect
            box = (r.x0 + mb.x0, mb.y1 - r.y1, r.x1 + mb.x0, mb.y1 - r.y0)
        elif rect:
            # из системы видимой страницы (верх-лево) в систему PDF (низ-лево, без поворота)
            r = pymupdf.Rect(rect) * pg.derotation_matrix if pg.rotation else pymupdf.Rect(rect)
            mb = pg.mediabox
            box = (r.x0 + mb.x0, mb.y1 - r.y1, r.x1 + mb.x0, mb.y1 - r.y0)
    field = field or next(f"Подпись{k}" for k in range(1, 999) if f"Подпись{k}" not in existing)
    meta = signers.PdfSignatureMetadata(field_name=field, reason=reason or None, location=location or None,
                                        contact_info=contact or None, name=name, md_algorithm="sha256")
    style = None
    tmp = out + ".signing"
    stamp_pdf = out + ".stamp.pdf"
    if box:
        # Внешний вид подписи рисуем сами (вектор, системный шрифт с кириллицей) и передаём фоном:
        # встроенная в pyHanko раскладка OpenType пишет ширины знаков не в тех единицах (текст «разъезжается»).
        from pyhanko.pdf_utils import layout
        from pyhanko.pdf_utils.content import ImportedPdfPage
        _draw_stamp(stamp_pdf, rect, signer.signing_cert, name, reason, location, show_text)
        style = stamp.TextStampStyle(stamp_text="", border_width=0, background=ImportedPdfPage(stamp_pdf),
                                     background_opacity=1.0,
                                     background_layout=layout.SimpleBoxLayoutRule(
                                         x_align=layout.AxisAlignment.ALIGN_MID, y_align=layout.AxisAlignment.ALIGN_MID,
                                         inner_content_scaling=layout.InnerScaling.STRETCH_FILL))
    spec = None if into else fields.SigFieldSpec(sig_field_name=field, on_page=page, box=box)
    src = path
    if os.path.abspath(path) == os.path.abspath(out):
        src = tempfile.mktemp(suffix=".pdf")
        shutil.copy2(path, src)
    try:
        with open(src, "rb") as inf:
            w = IncrementalPdfFileWriter(inf, strict=False)
            pdf_signer = signers.PdfSigner(meta, signer=signer, stamp_style=style, new_field_spec=spec)
            with open(tmp, "wb") as outf:
                pdf_signer.sign_pdf(w, output=outf)
        from .pages import _replace
        _replace(tmp, out)
    finally:
        if src != path:
            os.remove(src)
        for f in (tmp, stamp_pdf):
            if os.path.exists(f):
                os.remove(f)
    return {"path": out, "field": field, "signer": name, "size": os.path.getsize(out)}


def _draw_stamp(out: str, rect, cert, name: str, reason: str, location: str, show_text: bool = True):
    """Штамп видимой подписи: рамка, заголовок, владелец, дата, причина, место, номер сертификата."""
    import pymupdf
    w, h = rect[2] - rect[0], rect[3] - rect[1]
    doc = pymupdf.open()
    pg = doc.new_page(width=w, height=h)
    blue = (0.12, 0.31, 0.75)
    pg.draw_rect(pymupdf.Rect(0.75, 0.75, w - 0.75, h - 0.75), color=blue, fill=(1, 1, 1), fill_opacity=0.92,
                 width=1.2, radius=0.06)
    if show_text:
        font = _cyr_font()
        bold = str(FONTS_DIR / "arialbd.ttf") if (FONTS_DIR / "arialbd.ttf").exists() else font
        now = dt.datetime.now().astimezone()
        off = now.strftime("%z")
        lines = [("Подписано электронной подписью", True, blue),
                 (f"Владелец: {name}", False, (0, 0, 0)),
                 (f"Дата: {now.strftime('%d.%m.%Y %H:%M:%S')} (UTC{off[:3]}:{off[3:]})", False, (0, 0, 0))]
        if reason:
            lines.append((f"Причина: {reason}", False, (0, 0, 0)))
        if location:
            lines.append((f"Место: {location}", False, (0, 0, 0)))
        lines.append((f"Сертификат: {format(cert.serial_number, 'X')[:16]}", False, (0.35, 0.35, 0.35)))
        pad = max(3.0, min(w, h) * 0.06)
        fonts = {True: pymupdf.Font(fontfile=bold), False: pymupdf.Font(fontfile=font)}
        widest = max(fonts[b].text_length(t, 1) for t, b, _ in lines)
        size = min((w - 2 * pad) / widest, (h - 2 * pad) / (len(lines) * 1.25), 11)
        y = (h - len(lines) * size * 1.25) / 2 + size
        for t, b, col in lines:
            pg.insert_text((pad, y), t, fontsize=size, fontname="SB" if b else "SR", fontfile=bold if b else font, color=col)
            y += size * 1.25
    doc.save(out)
    doc.close()


def verify(path: str) -> dict:
    """Подписи файла: целостность (документ не менялся после подписи), охват, подписант.
    Доверие к сертификату не проверяется по хранилищу Windows — только «подпись цела»."""
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext
    out = []
    with open(path, "rb") as f:
        r = PdfFileReader(f, strict=False)
        for sig in r.embedded_signatures:
            cert = sig.signer_cert
            vc = ValidationContext(trust_roots=[cert], allow_fetching=False)
            try:
                st = validate_pdf_signature(sig, vc)
                intact, valid = st.intact, st.valid
                coverage = st.coverage.name if st.coverage else ""
                modified = st.modification_level.name if st.modification_level else ""
                when = st.signer_reported_dt.isoformat() if st.signer_reported_dt else None
            except Exception as e:                       # noqa: BLE001
                intact = valid = False
                coverage = modified = f"ошибка: {e}"
                when = None
            out.append({"field": sig.field_name, "signer": cert.subject.human_friendly if cert else "",
                        "intact": bool(intact), "valid": bool(valid), "coverage": coverage,
                        "modification": modified, "time": when,
                        "self_signed": bool(cert and cert.self_signed != "no")})
    return {"signatures": out}


def make_certificate(out: str, name: str, password: str, years: int = 3, email: str = "") -> dict:
    """Самоподписанный сертификат RSA-2048 в .pfx — для своей подписи, если сертификата от УЦ нет."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    attrs = [x509.NameAttribute(NameOID.COMMON_NAME, name)]
    if email:
        attrs.append(x509.NameAttribute(NameOID.EMAIL_ADDRESS, email))
    subj = x509.Name(attrs)
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subj).issuer_name(subj).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5)).not_valid_after(now + dt.timedelta(days=365 * years))
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=True, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION,
                                                  x509.ObjectIdentifier("1.2.840.113583.1.1.5")]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    enc = serialization.BestAvailableEncryption(password.encode()) if password else serialization.NoEncryption()
    Path(out).write_bytes(pkcs12.serialize_key_and_certificates(name.encode(), key, cert, None, enc))
    return {"path": out, "subject": cert.subject.rfc4514_string()}
