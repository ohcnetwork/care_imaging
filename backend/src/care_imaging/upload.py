"""Bound incoming multipart files before Django can spool an unbounded body."""

from django.core.files.uploadhandler import FileUploadHandler, StopUpload
from .tenancy import setting


class BoundedDicomUploadHandler(FileUploadHandler):
    chunk_size = 64 * 1024

    def __init__(self, request=None):
        super().__init__(request)
        self.total = 0
        self.limit = int(setting("CARE_IMAGING_MAX_INSTANCE_BYTES", 64 * 1024 * 1024))

    def receive_data_chunk(self, raw_data, start):
        self.total += len(raw_data)
        if self.total > self.limit:
            self.request._imaging_upload_limit_exceeded = True
            raise StopUpload(connection_reset=False)
        return raw_data

    def file_complete(self, file_size):
        return None
