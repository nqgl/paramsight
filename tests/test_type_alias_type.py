"""PEP 695 ``type`` aliases expand cleanly in TypeRef and GenericBaseModel."""

from typing import Literal

import pytest
from pydantic import BaseModel, ValidationError

from paramsight.generic_restored_basemodel.generic_basemodel import GenericBaseModel
from paramsight.generic_restored_basemodel.typeref import TypeRef


class First(BaseModel):
    value: int


class Second(BaseModel):
    text: str


class Box[T](BaseModel):
    item: T


class Pair[A, B](BaseModel):
    left: A
    right: B


type IntBox = Box[int]
type ChainedIntBox = IntBox
type Choice = First | Second
type Nothing = None
type SamePair[T] = Pair[T, T]
type NestedBox[T] = Box[Pair[T, str]]
type DefaultedBox[T = int] = Box[T]
type Items[T] = list[T]
type UnboundBox[T] = Box[T]
type RecursiveTree = int | list[RecursiveTree]


class RecursiveNode(GenericBaseModel):
    name: str
    children: tuple["RecursiveNode", ...] = ()


class Producer[T](GenericBaseModel):
    value: T


class OkProducer(Producer[Literal["ok"]]):
    pass


class Consumer[P: Producer[Literal["ok"]]](GenericBaseModel):
    producer: P


class Record[T](GenericBaseModel):
    value: T


class DefaultedRecord[T = IntBox](GenericBaseModel):
    value: T


class BoundedRecord[T: IntBox = IntBox](GenericBaseModel):
    value: T


def test_bare_and_chained_type_alias_roundtrip() -> None:
    for alias in (IntBox, ChainedIntBox, DefaultedBox):
        ref = TypeRef.from_ga(alias)
        assert TypeRef.model_validate_json(ref.model_dump_json()).get() is Box[int]


def test_parameterized_and_nested_type_alias_roundtrip() -> None:
    pair_ref = TypeRef.from_ga(SamePair[int])
    assert (
        TypeRef.model_validate_json(pair_ref.model_dump_json()).get() is Pair[int, int]
    )

    nested_ref = TypeRef.from_ga(NestedBox[First])
    assert (
        TypeRef.model_validate_json(nested_ref.model_dump_json()).get()
        is Box[Pair[First, str]]
    )

    inner_ref = TypeRef.from_ga(Box[IntBox])
    assert (
        TypeRef.model_validate_json(inner_ref.model_dump_json()).get() is Box[Box[int]]
    )


def test_union_and_none_type_alias_roundtrip() -> None:
    choice_ref = TypeRef.from_ga(Choice)
    assert TypeRef.model_validate_json(choice_ref.model_dump_json()).get() == (
        First | Second
    )

    none_ref = TypeRef.from_ga(Nothing)
    assert TypeRef.model_validate_json(none_ref.model_dump_json()).get() is type(None)


def test_generic_basemodel_with_pep695_default_and_explicit_alias() -> None:
    default_instance = DefaultedRecord(value=Box[int](item=42))
    restored = DefaultedRecord.model_validate_json(default_instance.model_dump_json())
    assert type(restored) is DefaultedRecord[Box[int]]
    assert restored.value == Box[int](item=42)

    explicit = Record[SamePair[int]](value=Pair[int, int](left=1, right=2))
    restored_explicit = Record.model_validate_json(explicit.model_dump_json())
    assert type(restored_explicit) is Record[Pair[int, int]]
    assert restored_explicit.value == Pair[int, int](left=1, right=2)

    bounded = BoundedRecord(value=Box[int](item=7))
    restored_bounded = BoundedRecord.model_validate_json(bounded.model_dump_json())
    assert type(restored_bounded) is BoundedRecord[Box[int]]
    assert restored_bounded.value == Box[int](item=7)

    wrong = Record[Box[str]](value=Box[str](item="nope"))
    with pytest.raises(ValidationError):
        BoundedRecord.model_validate_json(wrong.model_dump_json())


def test_finite_nested_parameterized_alias_expands_cleanly() -> None:
    ref = TypeRef.from_ga(Items[Items[int]])
    assert TypeRef.model_validate_json(ref.model_dump_json()).get() == list[list[int]]


def test_literal_generic_bound_and_recursive_generic_basemodel() -> None:
    consumer = Consumer[OkProducer](producer=OkProducer(value="ok"))
    restored = Consumer.model_validate_json(consumer.model_dump_json())
    assert type(restored) is Consumer[OkProducer]
    assert restored == consumer

    tree = RecursiveNode(name="root", children=(RecursiveNode(name="leaf"),))
    assert tree.model_dump() == {
        "name": "root",
        "children": ({"name": "leaf", "children": ()},),
    }
    restored_tree = RecursiveNode.model_validate_json(tree.model_dump_json())
    assert restored_tree == tree


def test_unresolved_and_recursive_type_aliases_fail_cleanly() -> None:
    with pytest.raises(TypeError, match="unresolved type parameters"):
        TypeRef.from_ga(UnboundBox)

    with pytest.raises(TypeError, match="recursive TypeAliasType"):
        TypeRef.from_ga(RecursiveTree)
