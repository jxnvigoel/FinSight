from datetime import UTC, datetime

from sqlalchemy import JSON, ForeignKey, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSON, list: JSON}


class Company(Base):
    __tablename__ = "companies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    country: Mapped[str | None]  # IN / US
    currency: Mapped[str | None]  # INR / USD
    is_financial: Mapped[bool] = mapped_column(default=False)
    is_placeholder: Mapped[bool] = mapped_column(default=False)  # named after a file until detected
    created_at: Mapped[str] = mapped_column(default=now)
    documents: Mapped[list["Document"]] = relationship(
        back_populates="company", cascade="all, delete-orphan", order_by="Document.fiscal_year.desc()"
    )


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    filename: Mapped[str]
    ext: Mapped[str]
    sha256: Mapped[str] = mapped_column(index=True)
    doc_type: Mapped[str | None]  # annual / quarterly / spreadsheet
    fiscal_year: Mapped[int | None]
    currency: Mapped[str | None]
    unit: Mapped[str | None]  # crore / lakh / million / thousand / billion / one
    unit_override: Mapped[str | None]  # set by the user when detection is wrong or impossible
    page_count: Mapped[int] = mapped_column(default=0)
    is_scanned: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(default="queued")  # queued / processing / ready / failed
    step: Mapped[str | None]
    progress: Mapped[float] = mapped_column(default=0)
    error: Mapped[str | None]
    warnings: Mapped[list] = mapped_column(default=list)
    uploaded_at: Mapped[str] = mapped_column(default=now)
    company: Mapped[Company] = relationship(back_populates="documents")
    pages: Mapped[list["Page"]] = relationship(cascade="all, delete-orphan")
    rows: Mapped[list["RawRow"]] = relationship(cascade="all, delete-orphan", order_by="RawRow.order_no")


class Page(Base):
    __tablename__ = "pages"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    page_no: Mapped[int]
    text: Mapped[str]


class RawRow(Base):
    """One printed line of a statement, exactly as it appears."""

    __tablename__ = "raw_rows"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    statement: Mapped[str]  # BS / PL / CF
    scope: Mapped[str]  # consolidated / standalone
    page_no: Mapped[int]
    order_no: Mapped[int]
    label: Mapped[str]
    section: Mapped[str | None]
    parent: Mapped[str | None]
    note_ref: Mapped[str | None]
    indent: Mapped[float] = mapped_column(default=0)
    is_total: Mapped[bool] = mapped_column(default=False)
    kind: Mapped[str] = mapped_column(default="money")  # money / per_share / count
    item_code: Mapped[str | None]
    map_method: Mapped[str | None]  # rule / ai / user
    map_rank: Mapped[int] = mapped_column(default=0)  # lower is the better match when several lines fit one item
    reader: Mapped[str] = mapped_column(default="layout")  # layout / ai / sheet
    cells: Mapped[list["RawCell"]] = relationship(
        back_populates="row", cascade="all, delete-orphan", order_by="RawCell.period_end.desc()"
    )
    document: Mapped[Document] = relationship(back_populates="rows")


class RawCell(Base):
    __tablename__ = "raw_cells"
    id: Mapped[int] = mapped_column(primary_key=True)
    row_id: Mapped[int] = mapped_column(ForeignKey("raw_rows.id"), index=True)
    fiscal_year: Mapped[int]
    period_end: Mapped[str]
    text: Mapped[str]  # as printed
    value: Mapped[float | None]  # in base units (rupees, dollars)
    bbox: Mapped[list | None]  # [x0, y0, x1, y1] as fractions of the page
    source_ref: Mapped[str | None]  # sheet!cell for spreadsheets
    corrected_value: Mapped[float | None]
    confirmed: Mapped[bool] = mapped_column(default=False)
    second_text: Mapped[str | None]  # what the AI second reader saw
    second_agrees: Mapped[bool | None]
    row: Mapped[RawRow] = relationship(back_populates="cells")

    @property
    def effective(self) -> float | None:
        return self.corrected_value if self.corrected_value is not None else self.value


class LineItem(Base):
    """Standardised figures built from raw rows. Rebuilt whenever anything underneath changes."""

    __tablename__ = "line_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    fiscal_year: Mapped[int]
    period_end: Mapped[str]
    scope: Mapped[str]
    item_code: Mapped[str]
    value: Mapped[float]
    kind: Mapped[str]  # reported / corrected
    cell_ids: Mapped[list]
    confidence: Mapped[float]
    is_active: Mapped[bool] = mapped_column(default=True)
    restates: Mapped[float | None]  # the older figure this one replaced


class Check(Base):
    __tablename__ = "checks"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    fiscal_year: Mapped[int]
    scope: Mapped[str]
    code: Mapped[str]
    title: Mapped[str]
    status: Mapped[str]  # pass / fail / warn / skip
    expected: Mapped[float | None]
    actual: Mapped[float | None]
    detail: Mapped[str]
    items: Mapped[list]


class LabelMap(Base):
    """Remembers how a printed label maps to a standard item, so nothing is asked twice."""

    __tablename__ = "label_map"
    __table_args__ = (UniqueConstraint("label", "statement", "section"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str]
    statement: Mapped[str]
    section: Mapped[str] = mapped_column(default="")
    item_code: Mapped[str | None]
    method: Mapped[str]  # ai / user


class LlmCache(Base):
    __tablename__ = "llm_cache"
    key: Mapped[str] = mapped_column(primary_key=True)
    provider: Mapped[str]
    model: Mapped[str]
    response: Mapped[str]
    created_at: Mapped[str] = mapped_column(default=now)


class LlmCall(Base):
    """A record of every request that left this laptop, and what was in it."""

    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[str] = mapped_column(default=now)
    day: Mapped[str] = mapped_column(index=True)
    provider: Mapped[str]
    model: Mapped[str]
    task: Mapped[str]
    document_id: Mapped[int | None]
    sent: Mapped[str]  # plain-English description of what was sent
    ok: Mapped[bool]
    error: Mapped[str | None]
    tokens_in: Mapped[int | None]
    tokens_out: Mapped[int | None]


class ChatThread(Base):
    """The conversation about one company. Stored on this laptop only."""

    __tablename__ = "chat_threads"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    title: Mapped[str | None]
    created_at: Mapped[str] = mapped_column(default=now)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("chat_threads.id", ondelete="CASCADE"), index=True)
    role: Mapped[str]  # user / assistant
    text: Mapped[str]  # the question, or the answer's first sentence
    payload: Mapped[dict]  # an answer's blocks, what it was about, and what to ask next
    created_at: Mapped[str] = mapped_column(default=now)
