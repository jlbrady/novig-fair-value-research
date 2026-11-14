"""Focused checks for the cross-repo TypeScript contract parser."""

from research.contract_conformance import (
    parse_ts_aliases,
    parse_typescript_interfaces,
    resolve_ts_aliases,
)


def test_interface_inheritance_is_merged_before_comparison():
    source = """
    export interface BaseDto {
      id: string;
      value: number | null;
    }

    export interface ChildDto extends BaseDto {
      label: string;
    }
    """

    resolved = resolve_ts_aliases(
        parse_typescript_interfaces(source),
        parse_ts_aliases(source),
    )

    assert set(resolved["ChildDto"].fields) == {"id", "value", "label"}
