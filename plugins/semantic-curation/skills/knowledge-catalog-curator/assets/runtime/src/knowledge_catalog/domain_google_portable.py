"""Match an explicitly selected Google publication to a portable receipt before restoring it."""

from pydantic import BaseModel, ConfigDict, Field

from . import domain_home
from .domain_google_proof import storage_evidence
from .domains import _id


class PortableGoogleScope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    project: str
    location: str
    scope_uid: str = Field(min_length=1, max_length=256, description="UID of the entry group or formal Google data domain.")
    confirmation: str = Field(pattern=r"^[0-9a-f]{64}$", description="Publication confirmation from the selected receipt.")

    def check(self, domain_id, revision, receipt):
        domain_id = _id(domain_id)
        if type(revision) is not int or revision < 1 or not isinstance(receipt, dict):
            raise ValueError("Select a portable Google publication with its receipt and positive revision.")
        home = domain_home.coordinates(self.project, self.location)
        if (receipt.get("domain_id") != domain_id or type(receipt.get("revision")) is not int
                or receipt["revision"] != revision or receipt.get("confirmation") != self.confirmation
                or domain_home.receipt_home(receipt) != home
                or (receipt.get("project", self.project), receipt.get("location", self.location)) != home):
            raise ValueError("The portable receipt differs from the selected domain, project, location, revision or confirmation.")
        mode = receipt.get("scope_mode", "data_domain")
        uid = receipt.get("entry_group_uid") if mode == "entry_group" else receipt.get("uid")
        if mode not in {"entry_group", "data_domain"} or self.scope_uid != uid or not self.scope_uid.strip():
            raise ValueError("The portable receipt does not identify the selected Google scope UID.")
        if receipt.get("editorial_content_version") != "v1" or (mode == "entry_group" and not receipt.get("native_entries")):
            raise ValueError("The portable receipt must identify its editorial tables and the entry group's native index.")
        try:
            storage_evidence(receipt, {"id": domain_id, "revision": revision, "project": self.project,
                                       "location": self.location, "binding": receipt.get("binding")})
        except (TypeError, KeyError) as exc:
            raise ValueError("The portable receipt has incomplete storage evidence.") from exc
