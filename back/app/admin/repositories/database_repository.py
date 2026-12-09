"""数据库只读浏览：表清单、行浏览与二进制下载。

表名、列名全部来自 SQLAlchemy 元数据白名单，不接受任意 SQL；
附件等二进制列在列表中只取长度，详情页按需下载。
"""

from __future__ import annotations

from dataclasses import dataclass

from shared.db.models import Base
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Table,
    Text,
    cast,
    func,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

PAGE_SIZE = 50


@dataclass(frozen=True)
class TableSummary:
    """一张表的浏览摘要。"""

    name: str
    comment: str
    row_count: int
    column_count: int


@dataclass(frozen=True)
class CrossTableHit:
    """跨表搜索在单张表内的命中。"""

    name: str
    comment: str
    match_count: int
    sample_pks: tuple[str, ...]


class DatabaseRepository:
    """全部数据表的只读访问。"""

    def __init__(self) -> None:
        self._tables: dict[str, Table] = dict(sorted(Base.metadata.tables.items()))
        self._comments: dict[str, str] = {}
        for mapper in Base.registry.mappers:
            cls = mapper.class_
            doc = (cls.__doc__ or "").strip().splitlines()
            self._comments[cls.__tablename__] = doc[0] if doc else ""

    def get_table(self, name: str) -> Table | None:
        """按表名取元数据；未知表名返回 None。"""
        return self._tables.get(name)

    def comment(self, name: str) -> str:
        """表对应模型的说明（docstring 首行）。"""
        return self._comments.get(name, "")

    @staticmethod
    def primary_key_column(table: Table) -> Column:
        """返回主键列；本项目的表均为单列主键。"""
        return next(iter(table.primary_key.columns))

    @staticmethod
    def binary_columns(table: Table) -> set[str]:
        """返回所有二进制列名。"""
        return {
            column.key
            for column in table.columns
            if isinstance(column.type, LargeBinary)
        }

    @staticmethod
    def searchable_columns(table: Table) -> list[str]:
        """返回可搜索的列名（排除二进制列）。"""
        return [
            column.key
            for column in table.columns
            if not isinstance(column.type, LargeBinary)
        ]

    @staticmethod
    def sortable_columns(table: Table) -> list[str]:
        """返回可安全排序的列名。

        排除二进制与 JSON 等没有排序语义的类型，避免数据库报错。
        """
        sortable_types = (
            String,
            Text,
            Integer,
            Float,
            Numeric,
            DateTime,
            Date,
            Boolean,
        )
        return [
            column.key
            for column in table.columns
            if isinstance(column.type, sortable_types)
        ]

    @staticmethod
    def _search_condition(
        table: Table,
        query: str,
        column_name: str = "",
    ) -> ColumnElement[bool] | None:
        """构造模糊匹配条件；查询为空时返回 None。

        文本列直接 ILIKE；其他类型（数字、时间、JSON）先转成文本再匹配，
        便于按 ID、金额、日期片段排查。LIKE 通配符会被转义。
        """
        needle = query.strip()
        if not needle:
            return None

        escaped = (
            needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        pattern = f"%{escaped}%"

        if column_name:
            columns = [table.columns[column_name]]
        else:
            columns = [
                column
                for column in table.columns
                if not isinstance(column.type, LargeBinary)
            ]

        conditions: list[ColumnElement[bool]] = []
        for column in columns:
            if isinstance(column.type, (String, Text)):
                conditions.append(column.ilike(pattern, escape="\\"))
            else:
                conditions.append(cast(column, String).ilike(pattern, escape="\\"))
        return or_(*conditions) if conditions else None

    async def list_tables(self, session: AsyncSession) -> list[TableSummary]:
        """统计全部表的行数与列数。"""
        summaries: list[TableSummary] = []
        for name, table in self._tables.items():
            count = await session.scalar(select(func.count()).select_from(table))
            summaries.append(
                TableSummary(
                    name=name,
                    comment=self.comment(name),
                    row_count=int(count or 0),
                    column_count=len(table.columns),
                )
            )
        return summaries

    async def count_rows(
        self,
        session: AsyncSession,
        table: Table,
        query: str = "",
        column_name: str = "",
    ) -> int:
        """统计单表行数；带查询条件时统计匹配行数。"""
        statement = select(func.count()).select_from(table)
        condition = self._search_condition(table, query, column_name)
        if condition is not None:
            statement = statement.where(condition)
        count = await session.scalar(statement)
        return int(count or 0)

    async def fetch_rows(
        self,
        session: AsyncSession,
        table: Table,
        offset: int,
        limit: int = PAGE_SIZE,
        query: str = "",
        column_name: str = "",
        sort_column: str = "",
        descending: bool = False,
    ) -> list[dict[str, object]]:
        """分页读取行；默认按主键升序，可按可排序列排序。"""
        statement = select(*self._selectable_columns(table))
        condition = self._search_condition(table, query, column_name)
        if condition is not None:
            statement = statement.where(condition)

        primary = self.primary_key_column(table)
        if sort_column and sort_column in self.sortable_columns(table):
            column = table.columns[sort_column]
            order = column.desc() if descending else column.asc()
            statement = statement.order_by(order, primary.asc())
        else:
            statement = statement.order_by(primary.asc())

        statement = statement.offset(offset).limit(limit)
        result = await session.execute(statement)
        return [dict(row._mapping) for row in result]

    async def fetch_row(
        self,
        session: AsyncSession,
        table: Table,
        pk_value: str,
    ) -> dict[str, object] | None:
        """按主键读取一行；二进制列只取长度。"""
        pk_column = self.primary_key_column(table)
        statement = select(*self._selectable_columns(table)).where(
            pk_column == pk_value
        )
        row = (await session.execute(statement)).first()
        return dict(row._mapping) if row is not None else None

    async def search_all(
        self,
        session: AsyncSession,
        query: str,
    ) -> list[CrossTableHit]:
        """在全部表的全部可搜索字段中查找关键词。

        Args:
            session: 数据库会话。
            query: 搜索关键词；空白时返回空列表。

        Returns:
            命中表列表，按命中行数降序；每张表附前 3 个主键样本。
        """
        needle = query.strip()
        if not needle:
            return []

        hits: list[CrossTableHit] = []
        for name, table in self._tables.items():
            condition = self._search_condition(table, needle)
            if condition is None:
                continue

            count = await session.scalar(
                select(func.count()).select_from(table).where(condition)
            )
            match_count = int(count or 0)
            if match_count == 0:
                continue

            pk_column = self.primary_key_column(table)
            result = await session.execute(
                select(pk_column)
                .where(condition)
                .order_by(pk_column.asc())
                .limit(3)
            )
            sample_pks = tuple(str(value) for (value,) in result)
            hits.append(
                CrossTableHit(
                    name=name,
                    comment=self.comment(name),
                    match_count=match_count,
                    sample_pks=sample_pks,
                )
            )

        hits.sort(key=lambda item: (-item.match_count, item.name))
        return hits

    async def fetch_blob(
        self,
        session: AsyncSession,
        table: Table,
        pk_value: str,
        column_name: str,
    ) -> bytes | None:
        """读取二进制列内容；列不存在或不是二进制列时返回 None。"""
        column = table.columns.get(column_name)
        if column is None or not isinstance(column.type, LargeBinary):
            return None

        pk_column = self.primary_key_column(table)
        value = await session.scalar(
            select(column).where(pk_column == pk_value)
        )
        if value is None:
            return None
        return bytes(value)

    def _selectable_columns(self, table: Table) -> list[object]:
        """构造查询列：二进制列替换为长度，避免列表加载大字段。"""
        columns: list[object] = []
        for column in table.columns:
            if isinstance(column.type, LargeBinary):
                columns.append(func.length(column).label(column.key))
            else:
                columns.append(column)
        return columns
