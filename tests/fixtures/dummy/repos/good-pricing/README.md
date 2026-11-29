# Pricing with the Strategy pattern (TEST DATA)

TEST DATA submission. TEST DATA submission. 

## Design

`DiscountStrategy` is an abstract base class with one method, `apply(amount)`. Each discount rule is its own class: `NoDiscount`, `PercentageDiscount`, `FixedDiscount`, `BulkDiscount`. `PriceCalculator` receives a strategy in its constructor, so new rules never change the calculator.

## Running the tests

```bash
python -m pytest
```

Boundaries covered: zero, negative and very large amounts.
