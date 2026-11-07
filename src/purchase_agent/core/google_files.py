"""Google Drive and Google Sheets through a service account.

GoogleFiles reads, with read-only scopes, so it can't change a file (Hard rule 4). A file uploaded to
Drive (an .xlsx, say) is downloaded as it is: the Sheets API refuses Office files. A Google Sheet's tab
is read as a grid of values.

DriveFolder only adds files to one folder: the stored copies of what people send (S9). A service account
has no storage of its own and can't own files in anyone's My Drive, so the folder must be in a shared
drive the account is a member of; every call says supportsAllDrives (Google's shared-drives guide,
checked 19 Oct 2026). It never changes or deletes a file.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import gspread
from gspread.utils import DateTimeOption, ValueRenderOption

READ_ONLY = ("https://www.googleapis.com/auth/drive.readonly",
             "https://www.googleapis.com/auth/spreadsheets.readonly")
DRIVE_FILES = "https://www.googleapis.com/drive/v3/files"
GOOGLE_SHEET = "application/vnd.google-apps.spreadsheet"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DRIVE_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
# Adding a file to a folder the app didn't create takes the full Drive scope; what the account may touch is
# set by sharing: a member of the media folder's shared drive, a viewer of NJT's source files.
ADD_FILES = ("https://www.googleapis.com/auth/drive",)


class GoogleFiles:
    def __init__(self, key_path: Path) -> None:
        self.gc = gspread.service_account(filename=str(key_path), scopes=READ_ONLY)

    def meta(self, file_id: str) -> dict:
        """name, mimeType, modifiedTime and, for an uploaded file, md5Checksum."""
        return self.gc.http_client.request("get", f"{DRIVE_FILES}/{file_id}", params={
            "fields": "name,mimeType,modifiedTime,md5Checksum", "supportsAllDrives": "true"}).json()

    def download(self, file_id: str, md5: str) -> bytes:
        """An uploaded file's bytes, checked against Drive's checksum."""
        data = self.gc.http_client.request("get", f"{DRIVE_FILES}/{file_id}", params={
            "alt": "media", "supportsAllDrives": "true"}).content
        if hashlib.md5(data).hexdigest() != md5:
            raise OSError(f"the download of Drive file {file_id} doesn't match its checksum")
        return data

    def export_xlsx(self, file_id: str) -> bytes:
        """A Google Sheet as an .xlsx: its formulas with their last computed values (Drive's files.export, read-only
        scope; exports are limited to 10 MB: Google's Drive API reference, checked 7 Nov 2026). The bytes differ on
        every export, so a Sheet's version is told by its modifiedTime, not a checksum."""
        return self.gc.http_client.request("get", f"{DRIVE_FILES}/{file_id}/export", params={"mimeType": XLSX}).content

    def tab(self, sheet_id: str, tab: str) -> list[list]:
        """A Google Sheet tab from A1: numbers as numbers, dates as the sheet shows them."""
        return self.gc.open_by_key(sheet_id).worksheet(tab).get_values(
            value_render_option=ValueRenderOption.unformatted,
            date_time_render_option=DateTimeOption.formatted_string)


class DriveFolder:
    def __init__(self, key_path: Path, folder_id: str) -> None:
        self.gc = gspread.service_account(filename=str(key_path), scopes=ADD_FILES)
        self.folder_id = folder_id

    def find(self, name: str) -> str | None:
        """The link of a file of that name already in the folder: an upload whose answer was lost isn't repeated."""
        q = f"name = '{name.replace(chr(39), '')}' and '{self.folder_id}' in parents and trashed = false"
        files = self.gc.http_client.request("get", DRIVE_FILES, params={
            "q": q, "fields": "files(id,webViewLink)", "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true", "corpora": "allDrives"}).json().get("files") or []
        return (files[0].get("webViewLink") or f"https://drive.google.com/file/d/{files[0]['id']}/view") if files else None

    def upload(self, name: str, content: bytes, mime: str) -> str:
        """Add the file (resumable upload: any size) and return its link, or the link of the one already there."""
        if found := self.find(name):
            return found
        start = self.gc.http_client.request("post", DRIVE_UPLOAD, json={"name": name, "parents": [self.folder_id]},
                                            params={"uploadType": "resumable", "supportsAllDrives": "true",
                                                    "fields": "id,webViewLink"},
                                            headers={"X-Upload-Content-Type": mime})
        done = self.gc.http_client.request("put", start.headers["Location"], data=content, headers={"Content-Type": mime})
        f = done.json()
        return f.get("webViewLink") or f"https://drive.google.com/file/d/{f['id']}/view"
