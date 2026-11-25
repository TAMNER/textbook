---
type: outcome
id: L1-LOAN-01a
level: 1
pathway: null
unit: '[[L1-LOAN-01]]'
statement: 'Learn the differences between the following interest rates: the annual percentage rate (APR), the actuarial rate, and the effective rate.'
year: 2020
sources: [msu]
status: draft
aliases: []
provenance: ['loan-16-1-d8b31c52:0002']
compiled: 530778a158d0ea821186cade63da8c45eaf63aa01d794efb9177f38d1851b194
---

## In plain words

A loan or a savings account can quote its interest rate in more than one way, and the three ways in common use do not mean the same thing even when the number printed next to them is identical. The reason is compounding: interest is often charged or credited several times a year, and once interest sits on top of earlier interest, how often that happens changes what you actually pay or earn.

The *actuarial rate* is the rate for one compounding period — the rate actually applied to the outstanding principal each time interest is charged. The *APR* is that periodic rate simply scaled up to a year by multiplying by the number of periods; it is an annual label for a periodic rate, and it ignores the interest-on-interest that occurs within the year. The *effective rate* is the rate that tells the truth on an annual basis: it is what you get by letting the actuarial rate compound for a full year.

A concrete case: 1% charged monthly on $1,000 means $10 of interest in month one, and in month two interest is charged on $1,010, so $10.10. That 1% is the actuarial rate; $1\% \times 12 = 12\%$ <!-- unverified --> is the APR; and because of the interest-on-interest the effective rate is higher than 12%. This is why two institutions advertising the same APR are not offering the same deal — the one compounding monthly is better for a saver and worse for a borrower than the one compounding annually. The chapter treats this as the first step in loan analysis, because loan interest rates play the role of opportunity costs in present value models, and you cannot use the right discount rate until you know which rate you have been handed.

## Key points

- Each rate travels under synonyms: the actuarial rate is also the compound, true, or periodic rate; the APR is also the annual or nominal rate; the effective rate is also the effective annual rate.
- The actuarial rate is the interest rate per compounding period (per conversion period), and it is the rate actually applied to the principal in each successive period.
- With $m$ compounding periods per year and APR $r^f$, the actuarial rate is $r^f/m$, so the APR is found from the actuarial rate by multiplying it by $m$.
- The APR is a pure annualisation of the periodic rate and therefore takes no account of interest earned on interest within the year.
- The effective rate is the actual interest measured on an annual basis, obtained by compounding the actuarial rate over one full year.
- When $m = 1$ <!-- unverified --> the actuarial rate, the APR, and the effective rate are all equal; for any $m > 1$ <!-- unverified --> the effective rate exceeds the APR.
- As the number of compounding periods per year rises, the gap between the APR and the effective rate widens.
- When comparing offers whose APRs carry different numbers of compounding periods per year, convert each to its effective rate first — comparing APRs alone is not a like-for-like comparison.
- Of two institutions quoting the same APR, a saver prefers monthly to annual compounding, because interest is then earned on interest credited earlier in the same year.

## Formulas

$$ r^e = \Big[ \Big(1+\dfrac{r^f}{m}\big)^m-1\Big ] $$

Here $r^e$ is the effective rate, $r^f$ is the APR entered as a decimal, $m$ is the number of compounding periods per year, and $r^f/m$ is the actuarial rate.

$$ \Big[\Big(1 + \dfrac {.12}{12}\Big)^{12}-1\Big] $$

The same expression with a 12% APR and monthly compounding substituted in: $r^f = .12$ <!-- unverified --> and $m = 12$ <!-- unverified -->.

$$ \lim_{m\to\infty} \left(1 + \dfrac {r^f}{m}\right)^m $$

The special compounding case in which the number of compounding periods per year is allowed to grow without limit; the chapter's text breaks off before reporting the limiting value of $r^e$.

## Worked example

Take an APR of 12% and ask what it is really worth under different compounding frequencies.

Quarterly compounding: set $r^f = .12$ <!-- unverified --> and $m = 4$ <!-- unverified -->. The actuarial rate is $.12/4 = 3\%$ <!-- unverified --> per quarter, and compounding it for a year gives $(1.03)^4 - 1 = 12.55\%$ <!-- unverified -->. In a spreadsheet this is the single entry `fx = ((1 + (B1 / B2))^B2) – 1` with the APR in B1 and $m$ in B2.

Monthly compounding: change $m$ to 12. The actuarial rate is 1% per month, and $(1.01)^{12} - 1 = 12.68\%$ <!-- unverified -->.

The APR is 12% in both cases, but the borrower pays 12.55% in the first and 12.68% in the second. Note the direction of the gap — it grows with $m$, which is exactly why the effective rate is the only one of the three that can be compared across offers.

## Links

- [[Compounding Frequency]] — prerequisite-for: the whole distinction between these three rates exists only because interest can be converted more than once a year.
- [[Present Value Models]] — see-also: the chapter's reason for pinning down which rate is which is that a loan rate is used as the opportunity cost in a present value model.

## Cards

```card
type: basic
id: L1-LOAN-01a-01
Q: What are the three interest rate definitions compared in this section, and what is each one's most common synonym?
A: The actuarial rate (also the compound, true, or periodic rate); the Annual Percentage Rate or APR (also the annual or nominal rate); and the effective interest rate (also the effective annual rate).
```

```card
type: cloze
id: L1-LOAN-01a-02
Text: With $m$ compounding periods per year, the actuarial rate equals {{c1::$r^f/m$}}, so the APR is recovered by multiplying the actuarial rate by {{c2::$m$}}.
```

```card
type: cloze
id: L1-LOAN-01a-03
Text: When $m = 1$ <!-- unverified --> the actuarial rate, the APR, and the effective rate are {{c1::all equal}}, and as $m$ increases the gap between the APR and the effective rate {{c2::widens}}.
```

```card
type: explain
id: L1-LOAN-01a-04
Q: Two savings institutions advertise the same APR, but one compounds monthly and the other annually. Explain which a saver should prefer and why the APR alone cannot settle the question.
A: The saver should prefer monthly compounding, because interest credited early in the year then itself earns interest for the rest of that year, while under annual compounding interest is earned within a year only on the principal and on interest from previous years. The APR cannot settle it because the APR is just the periodic rate multiplied by the number of periods and so ignores interest-on-interest within the year; converting both APRs to effective rates makes them comparable.
```

```card
type: calc
id: L1-LOAN-01a-05
Q: A loan quotes a 12% APR compounded quarterly. What is the actuarial rate, and what is the effective annual rate?
A: The actuarial rate is $.12/4 = 3\%$ <!-- unverified --> per quarter. The effective rate is $(1 + .03)^4 - 1 = 12.55\%$ <!-- unverified -->, which is above the 12% APR because interest is charged on interest three times within the year.
```

## Navigation

<!-- generated by `textbook index`; do not edit -->
- ↑ Section: [[L1-LOAN-01|L1-LOAN-01 · Comparing the Actuarial Rate, Annual Percentage Rate…]]
- → Next: [[L1-LOAN-01b|L1-LOAN-01b · Learn how to compute the APR, the actuarial rate, and…]]

Cards: `tag:L1-LOAN-01a`

Status: `INPUT[inlineSelect(option(draft), option(reviewed)):status]`
