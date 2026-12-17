import importlib
import inspect
import types
import warnings
from collections.abc import Callable
from functools import reduce
from operator import or_
from types import FunctionType
from typing import Any, Self, Union, override

from pydantic import AliasChoices, BaseModel, Field

from paramsight import get_args_at_base, takes_alias
from paramsight._paramsight import expand_type_alias
from paramsight.type_utils import get_origin_robust


def get_src(obj: Any) -> str:
    if obj.__module__ == "builtins":
        return "builtins"
    module = importlib.import_module(obj.__module__)
    return inspect.getsource(module)


class ObjRef[T = object](BaseModel):
    module: str
    obj_name: str = Field(validation_alias=AliasChoices("cls_name", "obj_name"))
    source_backup: str | None = None

    @classmethod
    def from_obj(
        cls,
        o: FunctionType | type,
        dynamic_okay: bool = False,
        *,
        include_source: bool = True,
    ) -> Self:
        module = o.__module__
        if module == "__main__":
            raise ValueError(f"cannot safe ref to {o}: module is __main__")
        name = o.__name__
        source_backup = get_src(o) if include_source else None
        test_module = importlib.import_module(module)
        test_obj = getattr(test_module, name)
        if test_obj is not o and not dynamic_okay:
            raise ValueError(
                f"cannot safe ref to {o}: test-imported object is not"
                f" the same object as the original: {test_obj} is not {o}"
                + ("\nhowever, they are equal" if test_obj == o else "")
                + "\nthis can be ignored by passing"
                + " dynamic_okay=True to ObjRef.from_obj()"
            )
        return cls(module=module, obj_name=name, source_backup=source_backup)

    @takes_alias
    @classmethod
    def get_t(cls) -> type[T]:
        (t,) = get_args_at_base(cls, ObjRef)
        return t  # type: ignore

    def get_obj(self, strict: bool = False) -> T:
        """Load an object and check the runtime part of its declared type.

        Callable parameter/return annotations are a static contract. At runtime
        only callability is checked; loading never invokes the target or infers
        a signature from its implementation.
        """
        module = importlib.import_module(self.module)
        obj = getattr(module, self.obj_name)
        if self.source_backup is not None and get_src(obj) != self.source_backup:
            warnings.warn(
                f"loaded source code for {self.obj_name!r} appears to have "
                f"changed since this model was serialized",
                stacklevel=2,
            )
            if strict:
                raise ValueError(
                    "loaded object source code has changed since this model was saved"
                )
        t = self.get_t()

        origin = get_origin_robust(t)
        if origin is Callable:
            valid = callable(obj)
        elif origin is type:
            import typing

            # type_t = get_args_at_base(t, type)
            (type_t,) = typing.get_args(t)
            valid = issubclass(obj, type_t)
        else:
            valid = isinstance(obj, t)
        if not valid:
            raise ValueError(f"loaded object is not of type {self.get_t()}: {obj}")
        return obj

    @override
    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}(module={self.module}, cls_name={self.obj_name})"
        )


class TypeRef(BaseModel):
    base: ObjRef[type]
    params: "tuple[TypeRef, ...] | None" = None

    @classmethod
    def from_ga(cls, ga: Any, *, include_source: bool = True) -> Self:
        return cls._from_ga(ga, include_source=include_source, seen_aliases=frozenset())

    @classmethod
    def _from_ga(
        cls,
        ga: Any,
        *,
        include_source: bool,
        seen_aliases: frozenset[int],
    ) -> Self:
        from paramsight.type_utils import get_args_robust, get_origin_robust

        ga, next_seen = expand_type_alias(ga, seen=seen_aliases)

        if ga is types.NoneType:
            return cls(
                base=ObjRef[type](
                    module="types",
                    obj_name="NoneType",
                    source_backup="builtins" if include_source else None,
                )
            )
        base = get_origin_robust(ga)
        args = get_args_robust(ga)
        assert (base is None) == (len(args) == 0)
        if base is None:
            assert isinstance(ga, type)
            return cls(
                base=ObjRef[type].from_obj(ga, include_source=include_source),
                params=None,
            )
        # A union is a type expression, not a generic class hierarchy. Its
        # members must not be projected through get_args_at_base.
        if base is types.UnionType or base is Union:
            return cls(
                base=ObjRef[type].from_obj(
                    types.UnionType, include_source=include_source
                ),
                params=tuple(
                    cls._from_ga(
                        arg_value,
                        include_source=include_source,
                        seen_aliases=next_seen,
                    )
                    for arg_value in args
                ),
            )
        arg_values = get_args_at_base(ga, base)
        return cls(
            base=ObjRef[type].from_obj(base, include_source=include_source),
            params=tuple(
                cls._from_ga(
                    arg_value,
                    include_source=include_source,
                    seen_aliases=next_seen,
                )
                for arg_value in arg_values
            ),
        )

    def get(self) -> type | types.GenericAlias | types.UnionType:
        if self.params is None:
            return self.base.get_obj()
        params = tuple(param.get() for param in self.params)
        if self.base.get_obj() is types.UnionType:
            if len(params) < 2:
                raise ValueError("A union reference requires at least two members")
            return reduce(or_, params)
        return self.base.get_obj()[*params]  # type: ignore # should be a generic type if it has params
