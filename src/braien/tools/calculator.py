"""A small arithmetic calculator that only evaluates numeric AST nodes."""

import ast
import math
from collections.abc import Mapping


MAX_MAGNITUDE = 1_000_000_000_000
MAX_EXPRESSION_LENGTH = 200
MAX_AST_NODES = 40


def _number(value: object) -> int | float:
    if type(value) not in {int, float}:
        raise ValueError("Csak számokkal tudok számolni.")
    if not math.isfinite(value) or abs(value) > MAX_MAGNITUDE:
        raise ValueError("A számolás eredménye túl nagy.")
    return value


def _evaluate(node: ast.AST) -> int | float:
    if isinstance(node, ast.Constant):
        return _number(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _evaluate(node.operand)
        return _number(value if isinstance(node.op, ast.UAdd) else -value)
    if isinstance(node, ast.BinOp):
        left = _evaluate(node.left)
        right = _evaluate(node.right)
        if isinstance(node.op, ast.Add):
            result = left + right
        elif isinstance(node.op, ast.Sub):
            result = left - right
        elif isinstance(node.op, ast.Mult):
            result = left * right
        elif isinstance(node.op, ast.Div):
            result = left / right
        elif isinstance(node.op, ast.FloorDiv):
            result = left // right
        elif isinstance(node.op, ast.Mod):
            result = left % right
        elif isinstance(node.op, ast.Pow):
            if abs(right) > 12:
                raise ValueError("A kitevő legfeljebb 12 lehet.")
            result = left**right
        else:
            raise ValueError("Ezt a műveletet nem támogatom.")
        return _number(result)
    raise ValueError("Csak alapműveleteket használhatsz.")


class CalculatorTool:
    name = "calculator"
    description = (
        "Biztonságosan kiszámol egy alapműveletet. Használd összeadáshoz, "
        "kivonáshoz, szorzáshoz, osztáshoz vagy hatványozáshoz."
    )
    parameters: dict[str, object] = {
        "type": "object",
        "properties": {
            "expression": {
                "type": "string",
                "description": "Például: (120 + 35) * 1.27",
            }
        },
        "required": ["expression"],
        "additionalProperties": False,
    }

    def execute(self, arguments: Mapping[str, object]) -> str:
        expression = arguments.get("expression")
        if not isinstance(expression, str) or not expression.strip():
            raise ValueError("Nem kaptam számolási kifejezést.")
        if len(expression) > MAX_EXPRESSION_LENGTH:
            raise ValueError("A kifejezés túl hosszú.")

        try:
            tree = ast.parse(expression, mode="eval")
        except SyntaxError as error:
            raise ValueError("Nem értem ezt a számolási kifejezést.") from error
        if sum(1 for _ in ast.walk(tree)) > MAX_AST_NODES:
            raise ValueError("A kifejezés túl összetett.")

        result = _evaluate(tree.body)
        if isinstance(result, float) and result.is_integer():
            result = int(result)
        return f"{expression} = {result}"
