"""Consistent error responses for the API.

Every error the API returns is shaped as {"error": "..."}: DRF validation
errors, routing/planning failures and unexpected 500s included.
"""


def _flatten_detail(detail):
    if isinstance(detail, list):
        return " ".join(str(item) for item in detail if item is not None)
    if isinstance(detail, dict):
        messages = []
        for field, errors in detail.items():
            if field == "non_field_errors":
                messages.extend(str(error) for error in errors)
            else:
                messages.append(f"{field}: " + "; ".join(str(error) for error in errors))
        return ". ".join(messages)
    return str(detail)


def api_exception_handler(exc, context):
    from rest_framework.response import Response
    from rest_framework.views import exception_handler as drf_exception_handler

    response = drf_exception_handler(exc, context)
    if response is not None:
        response.data = {"error": _flatten_detail(response.data)}
    return response
