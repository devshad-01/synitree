"""A JSON value, typed precisely enough that domain code never needs `Any`."""

type JSONValue = str | int | float | bool | list[JSONValue] | dict[str, JSONValue] | None
type JSONObject = dict[str, JSONValue]
