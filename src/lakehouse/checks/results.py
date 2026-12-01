class CheckResults:
    def __init__(self) -> None:
        self.passed = 0
        self.failures: list[str] = []

    def check(self, name: str, condition: bool, detail: str = "") -> None:
        if condition:
            self.passed += 1
        else:
            self.failures.append(name)
        status = "PASS" if condition else "FAIL"
        suffix = f"  [{detail}]" if detail else ""
        print(f"  {status}  {name}{suffix}")

    def finish(self) -> int:
        print(f"\n{'=' * 60}")
        print(f"passed: {self.passed}   failed: {len(self.failures)}")
        if self.failures:
            for name in self.failures:
                print(f"  FAILED: {name}")
            return 1
        print("all checks passed")
        return 0
