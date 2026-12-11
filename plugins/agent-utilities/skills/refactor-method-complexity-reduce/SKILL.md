---
name: refactor-method-complexity-reduce
description: Reduce a method's cognitive complexity to a specified threshold while preserving behavior. Use for complexity findings and targeted helper extraction.
---

# Refactor Method to Reduce Cognitive Complexity

## Objective
Identify the target method and complexity limit from the request or analyzer finding. Use the project's analyzer and configured rule to record the baseline when available. If no limit is specified, report the measured change without assuming a target.

Run the relevant tests before editing. Add a focused characterization test for an uncovered branch when the extraction could change exception order, short-circuiting, side effects or asynchronous behavior.

## Instructions

1. **Analyze the current method** to identify sources of cognitive complexity:
   - Nested conditional statements
   - Multiple if-else or switch chains
   - Repeated code blocks
   - Multiple loops with conditions
   - Complex boolean expressions

2. **Identify extraction opportunities**:
   - Validation logic that can be extracted into a separate method
   - Type-specific or case-specific processing that repeats
   - Complex transformations or calculations
   - Common patterns that appear multiple times

3. **Extract focused helper methods**:
   - Each helper should have a single, clear responsibility
   - Follow the project's naming conventions for validation helpers
   - Extract type-specific logic into handler methods
   - Create utility methods for common operations
   - Use appropriate access levels (static, private, async)

4. **Simplify the main method**:
   - Reduce nesting depth
   - Replace massive if-else chains with smaller orchestrated calls
   - Use switch statements where appropriate for cleaner dispatch
   - Ensure the main method reads as a high-level flow

5. **Preserve functionality**:
   - Maintain the same input/output behavior
   - Keep all validation and error handling
   - Preserve exception types and error messages
   - Ensure all parameters are properly passed to helpers

6. **Best practices**:
   - Make helper methods static when they don't need instance state
   - Use null checks and guard clauses early
   - Avoid creating unnecessary local variables
   - Consider using tuples for multiple return values
   - Group related helper methods together

## Implementation Approach

- Extract helper methods before refactoring the main flow
- Test incrementally to ensure no regressions
- Use meaningful names that describe the extracted responsibility
- Keep extracted methods close to where they're used
- Consider making repeated code patterns into generic methods

## Testing and Validation

1. Run the project's build or type checks and the tests for the method and its callers. Check exit codes and each runner's native summary. Verify that relevant tests actually ran. An empty selection, skipped suite or interrupted run leaves behavior unverified.
2. Compare failures with the baseline. Fix regressions and rerun the affected checks. Report pre-existing failures separately and keep unrelated changes out of scope.
3. Repeat the same complexity check for the method and inspect extracted helpers for new violations. Report the command, measured before and after values when available, threshold and test results. If the analyzer only reports violations, state whether the finding cleared. If the analyzer is unavailable, label the score unverified.
