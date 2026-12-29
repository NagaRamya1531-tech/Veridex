# Architecture review

Exercise each service import in a fresh interpreter. An in-process check would include modules loaded by tests. Keep behavioral checks for authorization and provider routing because dynamic imports can occur after startup.
