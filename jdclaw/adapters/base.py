from abc import ABC, abstractmethod
from typing import List

from ..http import HttpClient
from ..models import Job


class Adapter(ABC):
    company: str
    reliable_posted_at = True

    def __init__(self, http: HttpClient) -> None:
        self.http = http

    @abstractmethod
    def list_jobs(self, limit: int) -> List[Job]:
        raise NotImplementedError

    @abstractmethod
    def fetch_job_html(self, job: Job) -> str:
        raise NotImplementedError

    def hydrate_job(self, job: Job) -> Job:
        return job

    def list_jobs_page(self, page: int, page_size: int) -> List[Job]:
        if page != 1:
            return []
        return self.list_jobs(page_size)
