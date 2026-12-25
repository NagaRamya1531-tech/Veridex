"""Bounded, local RFC 5322/MIME decoding. No rendering or remote resource fetches."""

import re
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import PurePosixPath

from .contracts import Problem

MAX_MESSAGE_BYTES = 10 * 1024**2
MAX_PARTS = 64
MAX_ATTACHMENT_BYTES = 8 * 1024**2
MAX_TEXT_BYTES = 256 * 1024
MAX_ATTACHMENTS = 8
ID_PATTERN = r"<[A-Za-z0-9.!#$%&'*/+=?^_`{|}~-]{1,96}@[A-Za-z0-9.-]{1,96}>"
ID = re.compile(ID_PATTERN, re.ASCII)
SAFE_ATTACHMENT_TYPES = {".pdf", ".xlsx", ".pptx", ".docx"}


@dataclass(frozen=True)
class MailPart:
    path: str
    content_type: str
    body: bytes
    filename: str | None
    text: str | None


@dataclass(frozen=True)
class MailMessage:
    message_id: str
    thread_id: str
    references: tuple[str, ...]
    in_reply_to: str | None
    subject: str
    sender: str
    recipients: str
    date: str
    parts: tuple[MailPart, ...]


class StaticHtmlText(HTMLParser):
    """Extract literal text only; never execute markup, URLs, or attributes."""

    omitted = {
        "head",
        "script",
        "style",
        "template",
        "noscript",
        "svg",
        "iframe",
        "object",
    }
    blocks = {"p", "div", "br", "li", "tr", "td", "th", "section", "h1", "h2", "h3"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hidden: list[str] = []
        self.pieces: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.omitted:
            self.hidden.append(tag)
        elif not self.hidden and tag in self.blocks:
            self.pieces.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.hidden and tag == self.hidden[-1]:
            self.hidden.pop()
        elif not self.hidden and tag in self.blocks:
            self.pieces.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.pieces.append(data)


def _reject() -> Problem:
    return Problem(422, "malformed_email")


def _header(msg: EmailMessage, name: str, *, required: bool = False) -> str:
    values = msg.get_all(name, [])
    if len(values) > 1 or (required and not values):
        raise _reject()
    if not values:
        return ""
    value = values[0]
    result = str(value).strip()
    if (
        getattr(value, "defects", ())
        or len(result) > 4096
        or re.search(r"[\x00-\x08\x0a-\x1f\x7f]", result)
        or (required and not result)
    ):
        raise _reject()
    return result


def _ids(value: str) -> tuple[str, ...]:
    if not value:
        return ()
    found = tuple(value.split())
    if len(found) > 32 or any(not ID.fullmatch(item) for item in found):
        raise _reject()
    return found


def _leaf(part: EmailMessage, path: str) -> MailPart:
    mime = part.get_content_type()
    filename = part.get_filename()
    disposition = part.get_content_disposition()
    transfer = _header(part, "Content-Transfer-Encoding").lower()
    if transfer not in {"", "7bit", "8bit", "base64", "quoted-printable", "binary"}:
        raise Problem(415, "unsupported_email_transfer_encoding")
    payload = part.get_payload(decode=True)
    if not isinstance(payload, bytes) or part.defects:
        raise _reject()
    if filename or disposition == "attachment":
        if (
            not filename
            or len(filename) > 180
            or re.search(r"[/\\:\x00-\x1f\x7f]", filename)
            or PurePosixPath(filename).suffix.lower() not in SAFE_ATTACHMENT_TYPES
        ):
            raise Problem(415, "unsupported_email_attachment")
        if not payload or len(payload) > MAX_ATTACHMENT_BYTES:
            raise Problem(413, "email_attachment_limit")
        return MailPart(path, mime, payload, filename, None)
    if mime not in {"text/plain", "text/html"}:
        raise Problem(415, "unsupported_email_part")
    if len(payload) > MAX_TEXT_BYTES:
        raise Problem(413, "email_body_limit")
    # Only explicit, reviewed encodings. Lossy decoding could silently alter evidence.
    charset = (part.get_content_charset() or "us-ascii").lower()
    if charset not in {"utf-8", "us-ascii", "ascii", "iso-8859-1", "windows-1252"}:
        raise Problem(415, "unsupported_email_charset")
    try:
        text = payload.decode(charset, errors="strict")
    except (UnicodeError, LookupError) as exc:
        raise _reject() from exc
    if mime == "text/html":
        parser = StaticHtmlText()
        parser.feed(text)
        parser.close()
        text = "".join(parser.pieces)
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text):
        raise _reject()
    return MailPart(path, mime, payload, None, text)


def parse_email(raw: bytes) -> MailMessage:
    if not raw or len(raw) > MAX_MESSAGE_BYTES:
        raise Problem(413, "email_size_limit")
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw)
        if not isinstance(message, EmailMessage):
            raise _reject()
        message_id = _header(message, "Message-ID", required=True)
        if not ID.fullmatch(message_id):
            raise _reject()
        references = _ids(_header(message, "References"))
        replies = _ids(_header(message, "In-Reply-To"))
        if len(replies) > 1 or message_id in (*references, *replies):
            raise _reject()
        parent = replies[0] if replies else None
        if parent and references and parent != references[-1]:
            raise _reject()
        date = parsedate_to_datetime(_header(message, "Date", required=True))
        if date is None or date.tzinfo is None:
            raise _reject()
        subject = _header(message, "Subject", required=True)
        sender = _header(message, "From", required=True)
        recipients = _header(message, "To")
        count = 0

        def walk(part: EmailMessage, path: str, depth: int) -> list[MailPart]:
            nonlocal count
            count += 1
            if depth > 8 or count > MAX_PARTS:
                raise Problem(413, "email_part_limit")
            if part.defects or len(part.items()) > 64:
                raise _reject()
            for header in (
                "Content-Type",
                "Content-Disposition",
                "Content-Transfer-Encoding",
            ):
                _header(part, header)
            if not part.is_multipart():
                return [_leaf(part, path)]
            if part.get_filename() or part.get_content_disposition() == "attachment":
                raise Problem(415, "unsupported_email_attachment")
            children = part.get_payload()
            if not isinstance(children, list) or not children:
                raise _reject()
            result: list[MailPart] = []
            for index, child in enumerate(children, 1):
                if not isinstance(child, EmailMessage):
                    raise _reject()
                result.extend(walk(child, f"{path}.{index}", depth + 1))
            if part.get_content_type() == "multipart/alternative":
                # Alternative representations are not independent evidence. Decode
                # both for validation, prefer the nonempty plain-text representation.
                if any(item.filename is not None for item in result) or len(
                    result
                ) != len(children):
                    raise Problem(415, "unsupported_email_alternative")
                plain = [
                    item
                    for item in result
                    if item.content_type == "text/plain" and item.text
                ]
                html = [
                    item
                    for item in result
                    if item.content_type == "text/html" and item.text
                ]
                if len(plain) > 1 or len(html) > 1 or not (plain or html):
                    raise Problem(422, "ambiguous_email_alternative")
                return (plain or html)[:1]
            if part.get_content_type() != "multipart/mixed":
                raise Problem(415, "unsupported_email_multipart")
            return result

        parts = walk(message, "1", 1)
        if sum(part.filename is not None for part in parts) > MAX_ATTACHMENTS:
            raise Problem(413, "email_attachment_limit")
        if not any(part.text for part in parts):
            raise Problem(422, "empty_email_body")
        return MailMessage(
            message_id,
            references[0] if references else parent or message_id,
            references,
            parent,
            subject,
            sender,
            recipients,
            date.isoformat(),
            tuple(parts),
        )
    except (ValueError, TypeError, UnicodeError, RecursionError, IndexError) as exc:
        raise _reject() from exc
