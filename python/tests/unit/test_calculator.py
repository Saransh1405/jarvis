import pytest

from jarvis_ai.tools.calculator import CalculatorError, evaluate_expression, calculator_tool


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("2+2", "4"),
        ("99*101", "9999"),
        ("15*0.2", "3"),
        ("(10+5)/3", "5"),
        ("-3+10", "7"),
        ("2**8", "256"),
    ],
)
def test_evaluate_expression(expression: str, expected: str) -> None:
    assert evaluate_expression(expression) == expected


def test_evaluate_empty_expression() -> None:
    with pytest.raises(CalculatorError, match="empty"):
        evaluate_expression("   ")


def test_evaluate_rejects_unsafe_syntax() -> None:
    with pytest.raises(CalculatorError):
        evaluate_expression("__import__('os').system('ls')")

    with pytest.raises(CalculatorError):
        evaluate_expression("abs(-1)")


def test_asks_for_the_basis_before_the_sum() -> None:
    """A model that writes the sum first puts in a discount and only then sees that it doesn't apply."""
    tool = calculator_tool()
    assert list(tool.parameters["properties"]) == ["basis", "expression"]
    assert "basis" in tool.parameters["required"]
    assert tool.run({"expression": "2+2"}, None) == "4"  # a sum the user typed runs without a model
