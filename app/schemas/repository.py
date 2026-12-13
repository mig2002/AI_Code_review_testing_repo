from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict


class RepositoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    github_repo_id: int
    owner: str
    name: str
    full_name: str
    enabled: bool
    installation_id: int
    created_at: datetime


class RepositoryUpdate(BaseModel):
    enabled: bool
