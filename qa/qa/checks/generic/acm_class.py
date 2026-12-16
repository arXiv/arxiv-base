"""Generic ACM class checks."""

from qa.checks.models import Result, Offset, QaDataRegistry
from qa.checks.base import BaseGenericPatternCheck


class AcmClassHasValidFormat(BaseGenericPatternCheck):
    name = "acm_class_has_valid_format"
    display_name = "ACM Class Has Valid Format"
    id = 10075
    version = "1.0.0"
    description = "Each semicolon-separated ACM class in the value matches the expected ACM classification format."
    failure_message = "Contains an ACM class that doesn't match the expected format (e.g. 'F.2.2' or 'I.2.7')."

    _pattern = r"^[A-K]\.[0-9m](\.([0-9]{1,2}|m)(\.[a-o])?)?$"

    def _run(self, data_registry: QaDataRegistry) -> Result:
        v = getattr(getattr(data_registry, self.data), self.field)
        offsets = []
        named = []
        start = 0

        for acm_class in v.split(";"):
            idx = v.index(acm_class, start)
            end = idx + len(acm_class)
            stripped = acm_class.strip()
            if not self._compiled_pattern.match(stripped):
                offsets.append(Offset(start=idx, end=end))
                if stripped:
                    named.append(f"'{stripped}'")
            start = end

        if offsets:
            message = self.failure_message
            if named:
                message = f"{message.removesuffix('.')}: {', '.join(named)}."
            return self._result(passed=False, message=message, offsets=offsets)
        return self._result(passed=True)
