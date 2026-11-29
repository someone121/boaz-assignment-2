# TEST DATA: Homework 1, Refactor with the Strategy pattern

> TEST DATA. Invented assignment for testing Loomed's homework review.

## Task

You get a `PriceCalculator` with a long `if / elif` chain that picks a discount rule.

1. Introduce a `DiscountStrategy` interface with one method, `apply(amount) -> float`.
2. Move each rule into its own class.
3. Inject the strategy into the calculator's constructor.
4. Write unit tests for every strategy, including boundary values (0, negative amounts, large amounts).
5. Explain your design in a `README.md` (one page).

## Submission

Push to a Git repository and submit its URL. Graded with `rubric.md`.
