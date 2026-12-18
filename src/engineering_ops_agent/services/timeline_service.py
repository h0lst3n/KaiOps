import re
from datetime import time

from engineering_ops_agent.schemas import EvidenceSource, TimelineEntry


def extract_log_time(content: str) -> time | None:
    str_list = content.split(maxsplit=1)
    time_elem = str_list[0] if len(str_list) > 0 else None
    try:
        if time_elem and re.fullmatch(r"[0-9]{2}:[0-9]{2}:[0-9]{2}", time_elem):
            return time.fromisoformat(time_elem)
        return None
    except ValueError:
        return None


def build_timeline(sources: list[EvidenceSource]) -> list[TimelineEntry]:
    return [
        TimelineEntry(source_id=source.id, time_of_day=extract_log_time(source.content))
        for source in sources
    ]


def sort_timeline_by_time_of_day(entries: list[TimelineEntry]) -> list[TimelineEntry]:
    timeless_entries = list(filter(lambda entry: entry.time_of_day is None, entries))
    timed_entries = filter(lambda entry: entry.time_of_day is not None, entries)
    sorted_entries = sorted(timed_entries, key=lambda entry: entry.time_of_day)

    return sorted_entries + timeless_entries
