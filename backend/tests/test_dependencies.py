import ifcopenshell
from sqlalchemy import create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session


class Base(DeclarativeBase):
    pass


class ModelRecord(Base):
    __tablename__ = "model_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    global_id: Mapped[str] = mapped_column()


def test_ifcopenshell_initialization():
    file = ifcopenshell.file(schema="IFC4")
    project = file.create_entity("IfcProject", GlobalId="0000000000000000000001", Name="MasterplanTwinProject")
    assert project.is_a("IfcProject")
    assert project.GlobalId == "0000000000000000000001"


def test_sqlalchemy_v2():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        record = ModelRecord(global_id="3x9A_TestGlobalId")
        session.add(record)
        session.commit()

        stmt = select(ModelRecord).where(ModelRecord.global_id == "3x9A_TestGlobalId")
        result = session.scalars(stmt).one()
        assert result.global_id == "3x9A_TestGlobalId"
