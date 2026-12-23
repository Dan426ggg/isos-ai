from dataclasses import asdict, dataclass, field


@dataclass
class Competency:
    code: str
    kind: str
    text: str
    disciplines: list[str] = field(default_factory=list)


@dataclass
class Discipline:
    name: str
    credits: float = 1.0
    is_profile: bool = False


@dataclass
class Program:
    title: str
    competencies: list[Competency]
    disciplines: list[Discipline]
    heading: str = ""


@dataclass
class RefCompetency:
    code: str
    name: str
    block: str
    keywords: list[str]
    ai_core: bool
    required: bool
    auto_keywords: bool = False
    area: str = ""


@dataclass
class Reference:
    title: str
    competencies: list[RefCompetency]
    block_weights: dict[str, float] = field(default_factory=dict)
    professions: dict[str, dict[str, int]] = field(default_factory=dict)


def program_to_dict(p: Program) -> dict:
    return asdict(p)


def program_from_dict(d: dict) -> Program:
    return Program(
        title=d["title"],
        competencies=[Competency(**c) for c in d["competencies"]],
        disciplines=[Discipline(**x) for x in d["disciplines"]],
        heading=d.get("heading", ""),
    )
