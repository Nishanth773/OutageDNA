"""Short reference to a public incident, attached to findings."""

import datetime

from outagedna.models.base import FrozenModel


class IncidentRef(FrozenModel):
    """The short form of an incident attached to a finding."""

    id: str
    title: str
    organization: str
    date: datetime.date
    url: str
