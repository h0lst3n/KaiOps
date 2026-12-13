from engineering_ops_agent.schemas import EvidenceSource, EvidenceSourceType

def build_evidence_sources(logs: list[str]) -> list[EvidenceSource]:
    return [
        EvidenceSource(
            id=f"LOG-{index:03d}",
            source_type=EvidenceSourceType.LOG,
            content=log
        )
        for index, log in enumerate(logs, start=1)
    ]