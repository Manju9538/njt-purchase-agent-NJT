"""Store inbound files on receipt (spec §11): providers keep them only for days, so the sheet links our copy.

Always to local disk first (media.local_dir): the agent reads stock lists from there (B4). With media.store
gdrive, the jobs then copy each file to a Google Drive folder and the sheet links that copy:
core/google_files.py's DriveFolder.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path

from purchase_agent.core import capture

EXTENSIONS = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "application/pdf": ".pdf",
    "audio/ogg": ".ogg", "audio/mpeg": ".mp3", "video/mp4": ".mp4", "text/csv": ".csv",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-excel": ".xls",
}


def store(folder: Path, message_id: str, sent_at: datetime, content: bytes, content_type: str | None) -> Path:
    """Write the file under folder/YYYY-MM-DD/, named by the message id. Never overwrites."""
    ext = EXTENSIONS.get((content_type or "").split(";")[0].strip().lower(), ".bin")
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", message_id)[:120] or "media"
    path = folder / sent_at.strftime("%Y-%m-%d") / f"{safe}{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(content)
        capture.record("media_saved", ids={"message_id": message_id},
                       payload={"path": path.as_posix(), "content_type": content_type, "bytes": len(content),
                                "sha256": hashlib.sha256(content).hexdigest() if capture.active() else None})
    return path
