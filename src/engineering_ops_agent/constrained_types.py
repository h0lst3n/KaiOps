from typing import Annotated, TypeVar

from pydantic import Field

T = TypeVar("T")

NonBlankString = Annotated[str, Field(pattern=r"\S")]
NonEmptyString = Annotated[str, Field(min_length=1)]
NonNegativeInt = Annotated[int, Field(ge=0)]
NonEmptyList = Annotated[list[T], Field(min_length=1)]
