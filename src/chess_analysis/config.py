"""Load and validate the application configuration.

Every key is required: the YAML file is the only source of configured values.
"""

from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

import chess
import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)


class ConfigError(Exception):
    """The configuration cannot be used; the message names the offending keys."""


def _require_path_text(value: object) -> object:
    if not isinstance(value, str) or not value:
        raise ValueError("oczekiwano niepustej ścieżki")
    return value


def _require_file(path: Path) -> Path:
    if not path.is_file():
        raise ValueError(f"nie ma pliku {path}")
    return path


def _require_http_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError(f"oczekiwano adresu http lub https, jest {url!r}")
    return url


def _require_header_text(text: str) -> str:
    # Anything else cannot be sent in a request header.
    if not (text.isascii() and text.isprintable() and text == text.strip()):
        raise ValueError("oczekiwano znaków ASCII bez spacji na początku i końcu")
    return text


def _play(moves: list[str]) -> chess.Board:
    """Return the board reached by playing SAN moves from the initial position."""
    board = chess.Board()
    for ply, san in enumerate(moves, start=1):
        try:
            move = board.parse_san(san)
        except ValueError:
            move = chess.Move.null()
        # A null move ("--") parses, but it is not a move of an opening.
        if not move:
            raise ValueError(f"nielegalny ruch {san!r} (półruch {ply})")
        board.push(move)
    return board


NonEmptyText = Annotated[str, Field(min_length=1)]
LocalPath = Annotated[Path, Field(strict=False), BeforeValidator(_require_path_text)]
PositiveInt = Annotated[int, Field(ge=1)]
Share = Annotated[float, Field(ge=0, le=1)]
# Rating groups and speeds that the Lichess Opening Explorer accepts.
RatingGroup = Literal[0, 1000, 1200, 1400, 1600, 1800, 2000, 2200, 2500]
Speed = Literal["ultraBullet", "bullet", "blitz", "rapid", "classical", "correspondence"]
# The ranges that a position analysis accepts.
AnalysisDepth = Annotated[int, Field(ge=8, le=30)]
AnalysisLineCount = Annotated[int, Field(ge=1, le=10)]
# The widest range in which the games can be searched for a position.
MAX_SEARCH_DAYS = 90
MAX_SEARCH_MOVE = 20
SearchDays = Annotated[int, Field(ge=1, le=MAX_SEARCH_DAYS)]
SearchMaxMove = Annotated[int, Field(ge=1, le=MAX_SEARCH_MOVE)]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ServerConfig(_Section):
    port: Annotated[int, Field(ge=1, le=65535)]


class EngineProcessConfig(_Section):
    """What one Stockfish process may use."""

    threads: PositiveInt
    hash_mb: PositiveInt


class BackgroundEngineConfig(EngineProcessConfig):
    """What each of the Stockfish processes in the background may use."""

    # How many such processes run side by side.
    processes: PositiveInt


class EngineConfig(_Section):
    path: Annotated[LocalPath, AfterValidator(_require_file)]
    # The process that analyses the position on display.
    live: EngineProcessConfig
    # The processes behind every other analysis.
    background: BackgroundEngineConfig
    build_depth: PositiveInt
    analysis_depth: AnalysisDepth
    analysis_lines: AnalysisLineCount
    # Whether the moves of the game that the user is playing are taken, for its positions
    # to be analysed before it is over.
    prepare_games_in_progress: bool


class ExplorerConfig(_Section):
    url: Annotated[str, AfterValidator(_require_http_url)]
    ratings: Annotated[list[RatingGroup], Field(min_length=1)]
    speeds: Annotated[list[Speed], Field(min_length=1)]
    request_interval_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]


class RepertoireConfig(_Section):
    variant_count: PositiveInt
    split_move: PositiveInt
    min_move: PositiveInt
    target_move: PositiveInt
    min_branch_share: Share
    min_path_share: Share
    min_own_move_share: Share
    max_own_move_loss: Share
    min_mistake_share: Share
    opponent_mistake_loss: Share
    min_move_games: PositiveInt
    min_position_games: PositiveInt

    @model_validator(mode="after")
    def _line_lengths_are_ordered(self) -> "RepertoireConfig":
        if self.min_move > self.target_move:
            raise ValueError("min_move nie może być większe niż target_move")
        return self


class CatalogConfig(_Section):
    # The number of the user's move after which a main line shows the catalog position.
    position_move: PositiveInt
    # So many of the user's games in a variant add it to the repertoire.
    min_own_games: PositiveInt


class ClassificationConfig(_Section):
    excellent_max_loss: Share
    # By how much the expected result of the best move has to exceed that of the
    # second best one for a great move.
    great_min_gap: Share
    # The material, in pawns, that a brilliant move gives up at least.
    brilliant_min_sacrifice: PositiveInt
    # The expected result that a brilliant move leaves its side at least.
    brilliant_min_result: Share
    # A move is brilliant only where the alternative stays below this expected result.
    brilliant_max_alternative: Share
    good_max_loss: Share
    inaccuracy_max_loss: Share
    mistake_max_loss: Share
    material_loss_points: PositiveInt
    miss_material_gain: PositiveInt
    material_horizon_plies: PositiveInt
    min_depth: PositiveInt
    book_min_games: PositiveInt

    @model_validator(mode="after")
    def _loss_thresholds_are_ordered(self) -> "ClassificationConfig":
        if not (
            self.excellent_max_loss
            <= self.good_max_loss
            <= self.inaccuracy_max_loss
            <= self.mistake_max_loss
        ):
            raise ValueError(
                "progi muszą spełniać excellent_max_loss <= good_max_loss <= "
                "inaccuracy_max_loss <= mistake_max_loss"
            )
        return self


class Opening(_Section):
    # The id appears in URLs and data file names.
    id: Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
    name: NonEmptyText
    moves: Annotated[list[str], Field(min_length=1)]
    color: Literal["white", "black"]

    @field_validator("moves")
    @classmethod
    def _moves_are_legal(cls, moves: list[str]) -> list[str]:
        _play(moves)
        return moves

    def position(self) -> chess.Board:
        """The starting position of the opening, with its moves on the move stack."""
        return _play(self.moves)


class AssistantConfig(_Section):
    model: NonEmptyText


class ChessComConfig(_Section):
    # The name appears in the addresses that are asked.
    username: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")]
    # An HTTP header value.
    user_agent: Annotated[NonEmptyText, AfterValidator(_require_header_text)]
    poll_seconds: PositiveInt
    idle_poll_seconds: PositiveInt
    idle_after_minutes: PositiveInt


class GamesConfig(_Section):
    # Of the engine's analysis of every position of a collected game.
    analysis_depth: PositiveInt
    # Whether the analyses of earlier rules and shallower ones are made again, until
    # the user chooses.
    reanalyse_history: bool


class PositionSearchConfig(_Section):
    """The range of the search of the games for a position, until the user chooses one."""

    # Games that ended at most so many days back.
    days: SearchDays
    # Positions up to Black's move of this number.
    max_move: SearchMaxMove


class Config(_Section):
    server: ServerConfig
    data_dir: LocalPath
    engine: EngineConfig
    explorer: ExplorerConfig
    repertoire: RepertoireConfig
    # After `repertoire`, whose line lengths bound it.
    catalog: CatalogConfig
    classification: ClassificationConfig
    openings: Annotated[list[Opening], Field(min_length=1)]
    assistant: AssistantConfig
    chess_com: ChessComConfig
    games: GamesConfig
    position_search: PositionSearchConfig

    @field_validator("catalog")
    @classmethod
    def _catalog_position_lies_on_the_main_lines(
        cls, catalog: CatalogConfig, info: ValidationInfo
    ) -> CatalogConfig:
        # Absent when it is not valid itself.
        lines: RepertoireConfig | None = info.data.get("repertoire")
        if lines and not lines.min_move <= catalog.position_move <= lines.target_move:
            raise ValueError(
                "position_move musi być między repertoire.min_move a repertoire.target_move"
            )
        return catalog

    @field_validator("openings")
    @classmethod
    def _opening_ids_are_unique(cls, openings: list[Opening]) -> list[Opening]:
        seen: set[str] = set()
        for opening in openings:
            if opening.id in seen:
                raise ValueError(f"powtórzone id debiutu {opening.id!r}")
            seen.add(opening.id)
        return openings


def load_config(path: Path) -> Config:
    """Read the YAML file at `path` and validate it, or raise `ConfigError`."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ConfigError(f"Nie można odczytać konfiguracji {path}: {error}") from error
    try:
        return Config.model_validate(data)
    except ValidationError as error:
        raise ConfigError(_describe(path, error)) from error


def _describe(path: Path, error: ValidationError) -> str:
    reasons = {"missing": "brak klucza", "extra_forbidden": "nieznany klucz"}
    lines = [f"Błędna konfiguracja {path}:"]
    for problem in error.errors():
        key = ".".join(str(part) for part in problem["loc"]) or "(cały plik)"
        lines.append(f"  {key}: {reasons.get(problem['type'], problem['msg'])}")
    return "\n".join(lines)
