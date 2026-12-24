class EvaluationInvestigationError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        gateway_status_code: int,
        provider_status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.gateway_status_code = gateway_status_code
        self.provider_status_code = provider_status_code

    @property
    def abort_evaluation(self) -> bool:
        return self.provider_status_code in {401, 402, 403, 429}
