from datetime import date, datetime
from typing import Optional, List
from sqlalchemy import String, Text, Integer, Float, Date, DateTime, ForeignKey, UniqueConstraint, Boolean, Index
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Organisation(Base):
    """Platform F2: a firm (tenant). Every project and every user belongs to exactly one firm."""
    __tablename__ = "organisations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    # Platform F4: AI for this firm. ai_enabled None = the install's default (MT_AI_DEFAULT_ON); budget None = no cap
    ai_enabled: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    ai_monthly_token_budget: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_confidential: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    org_id: Mapped[Optional[int]] = mapped_column(ForeignKey("organisations.id"), nullable=True, index=True)  # F2 firm
    ai_enabled: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)  # F4: False switches AI off for this project

    # Masterplan Project Origin (established by first georeferenced model)
    origin_easting: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    origin_northing: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    origin_elevation: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    origin_crs: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    models: Mapped[List["ModelFile"]] = relationship(
        "ModelFile",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    live_values: Mapped[List["LiveValue"]] = relationship(
        "LiveValue",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    units: Mapped[List["Unit"]] = relationship(
        "Unit",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    commercial_data: Mapped[List["UnitCommercial"]] = relationship(
        "UnitCommercial",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    kpi_snapshots: Mapped[List["KPISnapshot"]] = relationship(
        "KPISnapshot",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    programme_activities: Mapped[List["ProgrammeActivity"]] = relationship(
        "ProgrammeActivity",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    programme_imports: Mapped[List["ProgrammeImport"]] = relationship(
        "ProgrammeImport",
        back_populates="project",
        cascade="all, delete-orphan",
    )
    cost_rates: Mapped[List["CostRate"]] = relationship(
        "CostRate",
        back_populates="project",
        cascade="all, delete-orphan",
    )


class ModelFile(Base):
    __tablename__ = "model_files"
    __table_args__ = (
        UniqueConstraint("project_id", "sha256", name="uq_project_sha256"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)  # User's original filename
    ifc_path: Mapped[str] = mapped_column(String(500), nullable=False)  # Stored as <model_id>.ifc
    frag_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)  # Stored as <model_id>.frag
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    # Status: uploaded | extracting | converting | ready | failed
    status: Mapped[str] = mapped_column(String(50), default="uploaded", index=True)
    error_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    warning_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    element_count: Mapped[int] = mapped_column(Integer, default=0)

    # Raw IFC Georeferencing
    crs: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    easting: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    northing: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    elevation: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rotation_deg: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    scale: Mapped[float] = mapped_column(Float, default=1.0)
    latitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    longitude: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Masterplan Relative Placement & Source
    place_x: Mapped[float] = mapped_column(Float, default=0.0)
    place_y: Mapped[float] = mapped_column(Float, default=0.0)
    place_z: Mapped[float] = mapped_column(Float, default=0.0)
    place_rot_deg: Mapped[float] = mapped_column(Float, default=0.0)
    georef_source: Mapped[str] = mapped_column(String(20), default="none")  # ifc | manual | none

    # Version Tracking
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    parent_model_id: Mapped[Optional[int]] = mapped_column(ForeignKey("model_files.id", ondelete="SET NULL"), nullable=True, index=True)
    is_latest: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", nullable=False, index=True)
    health_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # ISO 19650 status (app/info_status.py): suitability / authorisation code and revision (P01, C01 …)
    info_status: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    info_revision: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    project: Mapped["Project"] = relationship("Project", back_populates="models")
    elements: Mapped[List["Element"]] = relationship(
        "Element",
        back_populates="model",
        cascade="all, delete-orphan",
    )
    spatial_structures: Mapped[List["SpatialStructure"]] = relationship(
        "SpatialStructure",
        back_populates="model",
        cascade="all, delete-orphan",
    )
    properties: Mapped[List["PropertyRecord"]] = relationship(
        "PropertyRecord",
        back_populates="model",
        cascade="all, delete-orphan",
    )
    live_values: Mapped[List["LiveValue"]] = relationship(
        "LiveValue",
        back_populates="model",
        cascade="all, delete-orphan",
    )
    jobs: Mapped[List["Job"]] = relationship(
        "Job",
        back_populates="model",
        cascade="all, delete-orphan",
    )


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("model_files.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(50), default="process_ifc")
    status: Mapped[str] = mapped_column(String(50), default="queued", index=True)  # queued, running, completed, failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    log: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    # Platform job queue: which worker holds a running job, and its last sign of life (lease)
    locked_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    heartbeat_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)

    model: Mapped["ModelFile"] = relationship("ModelFile", back_populates="jobs")


class Element(Base):
    __tablename__ = "elements"
    __table_args__ = (
        Index("ix_element_model_storey", "model_id", "storey_global_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("model_files.id"), nullable=False, index=True)
    global_id: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    express_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    ifc_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    storey: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    storey_global_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    building: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    model: Mapped["ModelFile"] = relationship("ModelFile", back_populates="elements")


class SpatialStructure(Base):
    __tablename__ = "spatial"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("model_files.id"), nullable=False, index=True)
    global_id: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(50), nullable=False, index=True)  # site | building | storey | space
    name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    long_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    elevation: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    parent_global_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    model: Mapped["ModelFile"] = relationship("ModelFile", back_populates="spatial_structures")


class PropertyRecord(Base):
    __tablename__ = "property"
    __table_args__ = (
        Index("ix_property_pset_name", "pset", "name"),
        Index("ix_property_model_pset_name", "model_id", "pset", "name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("model_files.id"), nullable=False, index=True)
    global_id: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    pset: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    value_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    value_num: Mapped[Optional[float]] = mapped_column(Float, nullable=True, index=True)
    unit: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    model: Mapped["ModelFile"] = relationship("ModelFile", back_populates="properties")


class LiveValue(Base):
    __tablename__ = "live_value"
    __table_args__ = (
        Index("ix_live_value_proj_field", "project_id", "field"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), nullable=False, index=True)
    model_id: Mapped[Optional[int]] = mapped_column(ForeignKey("model_files.id"), nullable=True, index=True)
    global_id: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    field: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    value_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    value_num: Mapped[Optional[float]] = mapped_column(Float, nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    project: Mapped["Project"] = relationship("Project", back_populates="live_values")
    model: Mapped[Optional["ModelFile"]] = relationship("ModelFile", back_populates="live_values")


class LLMUsage(Base):
    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[Optional[int]] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    question: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    provider: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    mode: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False, index=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="viewer", index=True)  # "admin", "editor", "viewer"
    org_id: Mapped[Optional[int]] = mapped_column(ForeignKey("organisations.id"), nullable=True, index=True)  # F2 firm
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    sessions: Mapped[List["UserSession"]] = relationship("UserSession", back_populates="user", cascade="all, delete-orphan")


class UserSession(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # Secure session token
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    # Platform F2 step 2: the firm this session works in (None = the user's home firm)
    active_org_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    user: Mapped["User"] = relationship("User", back_populates="sessions")


class FieldVisibilityRule(Base):
    __tablename__ = "field_visibility_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    role: Mapped[str] = mapped_column(String(50), nullable=False, index=True)  # "viewer", "editor", "admin"
    pset: Mapped[str] = mapped_column(String(100), nullable=False, default="Live")
    field_name_contains: Mapped[str] = mapped_column(String(100), nullable=False, default="Price")
    is_visible: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Viewpoint(Base):
    __tablename__ = "viewpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    camera_position: Mapped[str] = mapped_column(Text, nullable=False)  # JSON: {x, y, z}
    camera_target: Mapped[str] = mapped_column(Text, nullable=False)    # JSON: {x, y, z}
    section_plane: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON: {normal, point, enabled}
    color_by: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    isolated_model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    hidden_element_guids: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON list
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    project: Mapped["Project"] = relationship("Project")


class ModelCheckResult(Base):
    __tablename__ = "model_check_results"
    __table_args__ = (
        Index("ix_mcr_project_severity", "project_id", "severity"),
        Index("ix_mcr_project_rule", "project_id", "rule_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    model_id: Mapped[Optional[int]] = mapped_column(ForeignKey("model_files.id", ondelete="CASCADE"), nullable=True, index=True)
    rule_id: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    rule_name: Mapped[str] = mapped_column(String(255), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # error | warning | info
    element_global_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    element_class: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    element_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON extra details
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    project: Mapped["Project"] = relationship("Project")
    model: Mapped[Optional["ModelFile"]] = relationship("ModelFile")


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        Index("ix_issue_project_status", "project_id", "status"),
        Index("ix_issue_guid", "guid", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guid: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)

    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="open", nullable=False)  # open | in_progress | closed
    priority: Mapped[str] = mapped_column(String(50), default="normal", nullable=False)  # low | normal | high | critical
    topic_type: Mapped[str] = mapped_column(String(50), default="Issue", nullable=False)  # Issue | Clash | Inquiry | Remark
    stage: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    creation_author: Mapped[str] = mapped_column(String(100), nullable=False, default="admin")
    creation_date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    modified_author: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    modified_date: Mapped[Optional[datetime]] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    assigned_to: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    due_date: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    viewpoint_data: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON viewpoint
    linked_elements: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON list of {model_id, global_id}
    snapshot_png_base64: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    markup_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # Vector markup JSON (T-034)
    concept_version_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("concept_versions.id", ondelete="SET NULL"), nullable=True
    )

    project: Mapped["Project"] = relationship("Project")
    comments: Mapped[List["IssueComment"]] = relationship(
        "IssueComment",
        back_populates="issue",
        cascade="all, delete-orphan",
        order_by="IssueComment.date.asc()",
    )


class IssueComment(Base):
    __tablename__ = "issue_comments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guid: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), nullable=False, index=True)

    author: Mapped[str] = mapped_column(String(100), nullable=False, default="admin")
    comment: Mapped[str] = mapped_column(Text, nullable=False)
    date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    modified_date: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    markup_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    viewpoint_data: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    snapshot_png_base64: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    issue: Mapped["Issue"] = relationship("Issue", back_populates="comments")


class Unit(Base):
    __tablename__ = "units"
    __table_args__ = (
        UniqueConstraint("project_id", "unit_key", name="uq_unit_project_key"),
        Index("ix_unit_project_sort", "project_id", "sort_key"),
        Index("ix_unit_project_building_storey", "project_id", "building", "storey"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    unit_key: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    sort_key: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    building: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    storey: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    unit_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    internal_area: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    balcony_area: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_area: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    key_source: Mapped[str] = mapped_column(String(50), nullable=False)  # model-explicit | excel | model-inferred
    source_note: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    model_id: Mapped[Optional[int]] = mapped_column(ForeignKey("model_files.id", ondelete="SET NULL"), nullable=True, index=True)
    member_element_guids: Mapped[str] = mapped_column(Text, default="[]", nullable=False)  # JSON list of element GUIDs
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    project: Mapped["Project"] = relationship("Project", back_populates="units")
    model: Mapped[Optional["ModelFile"]] = relationship("ModelFile")


class UnitCommercial(Base):
    __tablename__ = "unit_commercial"
    __table_args__ = (
        UniqueConstraint("project_id", "unit_key", name="uq_unit_commercial_proj_key"),
        Index("ix_unit_commercial_status", "project_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    unit_key: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(50), default="available", nullable=False)  # available | reserved | sold | blocked
    price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    currency: Mapped[Optional[str]] = mapped_column(String(20), default="AED", nullable=True)
    view: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_file: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    project: Mapped["Project"] = relationship("Project", back_populates="commercial_data")


class CommercialImport(Base):
    __tablename__ = "commercial_imports"
    __table_args__ = (
        Index("ix_commercial_import_project", "project_id", "imported_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    user_name: Mapped[str] = mapped_column(String(100), default="admin", nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    rows_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rows_valid: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rows_error: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)  # preview | committed | failed
    report_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    project: Mapped["Project"] = relationship("Project")


class KPISnapshot(Base):
    __tablename__ = "kpi_snapshots"
    __table_args__ = (
        Index("ix_kpi_snapshot_project_time", "project_id", "taken_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    taken_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    taken_by: Mapped[str] = mapped_column(String(100), default="system", nullable=False)
    reason: Mapped[str] = mapped_column(String(50), nullable=False, index=True)  # commercial-commit | manual | register-rebuild
    kpi_json: Mapped[str] = mapped_column(Text, nullable=False)

    project: Mapped["Project"] = relationship("Project", back_populates="kpi_snapshots")


class ProgrammeActivity(Base):
    """C2: one activity of the construction programme (P6 / MS Project export), linked to model elements by rule."""
    __tablename__ = "programme_activities"
    __table_args__ = (
        UniqueConstraint("project_id", "activity_id", name="uq_programme_activity"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # row order in the file (tie-break)
    activity_id: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    building: Mapped[str] = mapped_column(String(255), default="", nullable=False)  # model file / series, "" = all
    level: Mapped[str] = mapped_column(String(255), default="", nullable=False)  # storey name(s) ";"-separated, "" = all
    category: Mapped[str] = mapped_column(String(255), default="", nullable=False)  # Structure | Walls | ... | IfcXxx
    global_ids: Mapped[str] = mapped_column(Text, default="[]", nullable=False)  # explicit element GUIDs (JSON list)
    planned_start: Mapped[date] = mapped_column(Date, nullable=False)
    planned_finish: Mapped[date] = mapped_column(Date, nullable=False)
    actual_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    actual_finish: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    percent_complete: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    linked_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    project: Mapped["Project"] = relationship("Project", back_populates="programme_activities")


class ProgrammeImport(Base):
    __tablename__ = "programme_imports"
    __table_args__ = (
        Index("ix_programme_import_project", "project_id", "imported_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    user_name: Mapped[str] = mapped_column(String(100), default="admin", nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    data_date: Mapped[date] = mapped_column(Date, nullable=False)  # programme status date ("data date" in P6)
    rows_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rows_valid: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rows_error: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)  # committed
    report_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    project: Mapped["Project"] = relationship("Project", back_populates="programme_imports")


class CostRate(Base):
    """C3: one line of the project's rate sheet (confidential, like prices: never shown to viewers)."""
    __tablename__ = "cost_rates"
    __table_args__ = (
        UniqueConstraint("project_id", "code", name="uq_cost_rate_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    category: Mapped[str] = mapped_column(String(255), default="", nullable=False)  # Structure | Walls | ... | IfcXxx
    type_filter: Mapped[str] = mapped_column(String(255), default="", nullable=False)  # part of the element/type name
    building: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    level: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    measure: Mapped[str] = mapped_column(String(20), nullable=False)  # count | area | volume | length
    rate: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="AED", nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    imported_by: Mapped[str] = mapped_column(String(100), default="admin", nullable=False)
    filename: Mapped[str] = mapped_column(String(255), default="", nullable=False)

    project: Mapped["Project"] = relationship("Project", back_populates="cost_rates")


class AuditEntry(Base):
    """Platform: append-only audit trail (who changed or exported what). Written by app.audit; never updated or deleted
    by the app."""
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    org_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    username: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    action: Mapped[str] = mapped_column(String(255), nullable=False, index=True)  # the route pattern
    project_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    object_ids: Mapped[str] = mapped_column(String(500), nullable=False, default="")  # e.g. "model_id=12 issue_id=3"
    status: Mapped[int] = mapped_column(Integer, nullable=False)


class Membership(Base):
    """Platform F2 step 2: a user's role in a firm other than their home firm (users.org_id + users.role)."""
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "org_id", name="uq_membership_user_org"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="viewer")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class ProjectGuest(Base):
    """Platform F2 step 2: a guest (client, consultant, contractor) with access to one project only, until expires_at."""
    __tablename__ = "project_guests"
    __table_args__ = (UniqueConstraint("project_id", "user_id", name="uq_guest_project_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="viewer")  # viewer | editor (never admin)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    invited_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class Invitation(Base):
    """Platform F2 step 2: a one-time invitation link (only the SHA-256 of the token is stored)."""
    __tablename__ = "invitations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organisations.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # member | guest
    role: Mapped[str] = mapped_column(String(50), nullable=False)
    project_id: Mapped[Optional[int]] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    guest_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # guest access length after accepting
    note: Mapped[str] = mapped_column(String(200), nullable=False, default="")  # e.g. who it is for (no secrets)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_by: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    accepted_user_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class HandoverDocument(Base):
    """Handover: a warranty, O&M manual, datasheet, certificate or drawing for a project. The file lives in project
    storage (local or S3); links say which units / elements it belongs to."""
    __tablename__ = "handover_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    doc_type: Mapped[str] = mapped_column(String(30), nullable=False, default="other")
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    uploaded_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    info_status: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)  # ISO 19650 code (app/info_status.py)
    info_revision: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)


class InfoStatusHistory(Base):
    """ISO 19650: every change of a model's or document's status code / revision. Append-only."""
    __tablename__ = "info_status_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # model | document
    object_id: Mapped[int] = mapped_column(Integer, nullable=False)
    from_code: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    to_code: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    from_revision: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    to_revision: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    changed_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class HandoverLink(Base):
    """Handover: one document linked to one element (model + GlobalId) or one unit (unit key)."""
    __tablename__ = "handover_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("handover_documents.id", ondelete="CASCADE"), nullable=False, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # element | unit
    model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    global_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, index=True)
    unit_key: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, index=True)
    label: Mapped[str] = mapped_column(String(255), nullable=False, default="")  # element name / unit key when linked


class ShareLink(Base):
    """Buyer / investor link: opens one project read-only, without an account, until it expires or is revoked.
    Behind it is a hidden viewer account ('share:…') that is a guest of that one project; the token is stored hashed."""
    __tablename__ = "share_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # project | tour | unit
    target: Mapped[str] = mapped_column(String(200), nullable=False, default="")  # tour id or unit key
    label: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    view_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_viewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class ConceptVersion(Base):
    """A design option handed over from REA Spacio as a Concept Package (docs/platform/CONCEPT_PACKAGE_V0.md).
    The package file is kept unchanged in project storage; this row holds the summary shown in lists."""
    __tablename__ = "concept_versions"
    __table_args__ = (UniqueConstraint("project_id", "package_id", name="uq_concept_project_package"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    package_id: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_package_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    option_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    source_project: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    exported_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    imported_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    inputs_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    outputs_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    verified: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)  # None = could not verify here
    verify_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    totals_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    finance_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")  # confidential: editors and admins only
    unit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    on_site: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)  # shown on the site for everyone
    # placement on the site: metres east/north of the project origin, turn in degrees (CCW from grid north)
    place_x: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    place_y: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    place_rot_deg: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    placement_source: Mapped[str] = mapped_column(String(10), nullable=False, default="none")  # map | manual | none
    placement_note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class ConceptDecision(Base):
    """Decision Room: two or three concept versions compared side by side, and the record of which one was approved,
    by whom, when and why. Once decided (or withdrawn) the record does not change; a new question is a new decision."""
    __tablename__ = "concept_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    option_ids_json: Mapped[str] = mapped_column(Text, nullable=False)  # [concept_versions.id, ...] in the order shown
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open")  # open | decided | withdrawn
    created_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    chosen_concept_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    chosen_label: Mapped[str] = mapped_column(String(300), nullable=False, default="")  # "v3 · Option B", kept as decided
    decided_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")  # the figures as they were when decided
    cited_markup_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")  # cited issue markup ids (T-034)


class ApiToken(Base):
    """A read-only key that lets another application on this machine (REA Spacio) read model outlines.

    The key is shown once when it is made and stored only as a SHA-256 hash, like a share link. It carries one
    scope and may be tied to a single project; it never grants writing, and it is refused once revoked or past
    its expiry."""
    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    label: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    scope: Mapped[str] = mapped_column(String(50), nullable=False, default="models:read")
    project_id: Mapped[Optional[int]] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    created_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AIChangeLog(Base):
    """Append-only log of changes made by AI keys with reversible undo history."""
    __tablename__ = "ai_change_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    token_id: Mapped[Optional[int]] = mapped_column(ForeignKey("api_tokens.id", ondelete="SET NULL"), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    kind: Mapped[str] = mapped_column(String(50), nullable=False)  # "model_placement" | "issue_created"
    object_id: Mapped[str] = mapped_column(String(100), nullable=False)
    before_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    after_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    undone_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class IdsDocument(Base):
    """An IDS file (buildingSMART Information Delivery Specification) uploaded to a project; checked on demand (app/ids.py)."""
    __tablename__ = "ids_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    xml: Mapped[str] = mapped_column(Text, nullable=False)
    specification_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    uploaded_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class FmAsset(Base):
    """Facility management: what Masterplan Twin knows about one managed asset (a COBie component) beyond the model.
    Keyed by GlobalId within the project, so the record survives new model versions."""
    __tablename__ = "fm_assets"
    __table_args__ = (UniqueConstraint("project_id", "global_id", name="uq_fm_asset_project_guid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    global_id: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    asset_tag: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    serial_number: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    installation_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    warranty_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    warranty_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    service_interval_months: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    last_service_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    condition: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)  # good | fair | poor | failed
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class FmServiceLog(Base):
    """Facility management: one service visit on an asset (planned or reactive). Append-only."""
    __tablename__ = "fm_service_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("fm_assets.id", ondelete="CASCADE"), nullable=False, index=True)
    service_date: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="planned")  # planned | reactive | inspection
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    done_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class PendingCreditCharge(Base):
    """T-021: Unpaid or deferred credit charges in hosted mode (MT_HOSTED=1).

    - status='deferred': IFC upload accepted (202); charged by the worker only when conversion succeeds.
    - status='pending': work succeeded but /internal/usage failed transiently; retried with backoff using the same request_id.
    - status='charged' | 'failed' | 'cancelled': terminal states.
    T-037: no session token is stored; the worker charges by REA account id (from `username`, 'rea:<id>')
    through the account service's service-key route /internal/usage-by-user.
    """
    __tablename__ = "pending_credit_charges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    model_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    next_retry_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    charged_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class UserOnboarding(Base):
    """T-022: Server-side per-user onboarding state (demo project seeding + first-run guide dismissal)."""
    __tablename__ = "user_onboarding"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    demo_project_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    demo_seeded: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    guide_dismissed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    guide_step: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class UserPreference(Base):
    """T-023: Server-side per-user UI preferences (language and Arabic-Indic numerals)."""
    __tablename__ = "user_preferences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    lang: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)  # "en" | "ar" | None (browser default)
    arabic_indic_digits: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)



