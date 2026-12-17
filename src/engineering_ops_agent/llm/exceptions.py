class LLMError(Exception):
    pass


class LLMInvalidResponseError(LLMError):
    pass


class LLMConnectionError(LLMError):
    pass


class LLMTimeoutError(LLMError):
    pass


class LLMRateLimitError(LLMError):
    pass


class LLMIncompleteResponseError(LLMInvalidResponseError):
    pass


class LLMRefusalError(LLMInvalidResponseError):
    pass


class LLMEmptyResponseError(LLMInvalidResponseError):
    pass
