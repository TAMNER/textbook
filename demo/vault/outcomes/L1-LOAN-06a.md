---
type: outcome
id: L1-LOAN-06a
level: 1
pathway: null
unit: '[[L1-LOAN-06]]'
statement: Learn how to find the effective rate for several disguised interest rate loans including discount loans and points added loans.
year: 2020
sources: [msu]
status: draft
aliases: []
provenance: ['loan-16-6-07b85d38:0001']
compiled: f11f0ce99fb8d8d398cf6d08285e6b76832cdd8d6cc47e6ae0d16e56e1ac0fa2
---

## In plain words

A lender can make a loan cost more than its advertised rate without ever quoting a higher rate. Instead of raising the number on the contract, the lender changes what the borrower actually receives or what the borrower actually owes interest on. Loans built this way are called disguised interest rate loans, and the skill here is to strip the disguise off and report the rate the borrower is truly paying.

Two common disguises are the discount loan and the points-added loan. In a discount loan, the interest is taken out of the cheque at the front: the borrower asks for $10,000, signs for $10,000, repays as though $10,000 were borrowed, but walks out with only $7,500. In a points-added loan, the borrower receives the full amount but a closing fee is folded into the balance being repaid, so the payments are sized for a larger loan than was actually received. Either way the payment stream is the same as some honest constant payment loan at a higher rate, and the job is to find that rate.

The method is always the same three steps. Work out the payment the borrower actually makes, work out the amount the borrower actually got, then ask what periodic rate makes those payments repay that amount. That periodic (actuarial) rate times $m$ is the APR; compounding it over a year gives the effective rate. Both numbers are usually a long way above the stated rate — a 12.5% discount loan in the example below is really a 33.55% effective rate — which is exactly why the disguise is worth undoing.

## Key points

- A disguised interest rate loan raises the borrower's true cost by some device other than raising the stated interest rate on the contract.
- The standard devices are discounting interest off the front, charging interest as if the original balance stayed outstanding (an add-on loan), charging a closing fee or points, and compounding interest more often than payments are made.
- Every one of these devices pushes the effective rate above the stated rate, never below it.
- In a discount loan the borrower receives $L_0(1 - r^d n)$ but repays as though $L_0$ had been borrowed, with payments of $L_0 / mn$.
- To find the true rate on any disguised loan, treat the actual payments as a constant payment loan that retires the amount actually received, and solve for the rate.
- Solving for the rate means reading the uniform series present value factor backwards, which in a spreadsheet is the `RATE` function with the term, the payment and the present value.
- Scaling a payment of 1 means the present value you key into `RATE` is simply the required value of the $US_0$ factor.
- The actuarial rate returned is per period; multiply by $m$ for the APR and compound it $m$ times for the effective rate $r^e$.
- A points-added loan charges points $p$ as a fraction of the loan, so payments are sized on $L_0 + pL_0$ while the borrower receives only $L_0$.
- For points, the true rate is the one whose factor equals the stated-rate factor divided by $(1 + p)$.
- A $10,000 two-year discount loan with $2,500 of interest removed carries a stated rate of 12.5% but an APR of 29.3% and an effective rate of 33.55%.
- A 12% three-year monthly loan with a 3% closing fee carries an APR of 13.83% and an effective rate of 14.71%.

## Formulas

$$ L_0^d = L_0(1-r^dn) $$

$L_0^d$ is the cash the borrower actually receives on a discount loan, $L_0$ the loan requested, $r^d$ the stated (disguised) annual rate and $n$ the term in years.

$$ A = \dfrac{L_0}{mn} $$

$A$ is the constant payment on a discount loan, equal to the full face amount spread over all $mn$ payments, $m$ payments a year for $n$ years; note that the payment is based on $L_0$, not on the smaller amount received.

$$ US_0\left(\dfrac{r^f}{mv}, mn\right) = mn(1-r^dn) $$

$US_0$ is the uniform series present value factor and $r^f$ is the true actuarial rate being solved for, applied per period as $r^f/m$ — the source prints $mv$ in the denominator here, which is a slip for $m$, as its own worked numbers confirm. The right-hand side is what the factor must equal once the payment has been scaled to 1, so it is the present value you key into `RATE`.

$$ A = \dfrac {L_0 + pL_0}{ US_0\left(\dfrac{r^d}{m}, mn\right)} $$

$p$ is the points charged as a fraction of the loan, so the payment is the one that retires the loan plus its points at the stated rate $r^d$.

$$ US_0\left(\dfrac{r^f}{m}, mn\right) = \dfrac {US_0\left(\dfrac{r^d}{m}, mn\right)}{(1+p)} $$

The condition for the true rate $r^f$ on a points-added loan: its factor is the stated-rate factor shrunk by the points, because the same payment must now retire a smaller amount received.

## Worked example

**A discount loan.** A consumer borrows $10,000 for two years, with $2,500 deducted up front for interest, repaid monthly. The payment is $416.67 = ($10,000/24), since the payment is sized on the face amount. Confirm the stated rate first:

$$ r^d = \dfrac{L_0- L_0^d}{nL_0} = \dfrac{\$2,500}{(2)(\$10,000)} = 12.5\% $$

Now find the factor the true rate must produce:

$$ US_0\left(\dfrac{r^f}{m}, mn\right) = mn(1-r^dn) = 24[1-(.125)(2)] = 18.000 $$

Keying the Excel `RATE` function with 24 periods, a payment of $-1$ and a present value of 18 returns an actuarial monthly rate of 2.44%. Multiplying by 12 gives an APR of 29.3%, and compounding gives the effective rate $r^e = (1.0244)^{12} - 1 = 33.55\%$ <!-- unverified -->. Against a stated 12.5%, the disguise is substantial.

**A points-added loan.** A bank offers 12% with monthly payments for three years and a 3% closing fee. The required factor is:

$$ US_0\left(\dfrac{r^f}{m}, mn\right) = \dfrac {US_0\left(\dfrac{r^d}{m}, mn\right)}{(1+p)} = \dfrac {US_0(1\%, 36)}{1.03} = \dfrac {30.1075}{1.03} = 29.23 $$

Keying `RATE` with 36 periods, a payment of $-1$ and a present value of 29.23 returns a monthly actuarial rate of 1.15%, an APR of 13.83%, and an effective rate $r^e = (1.0115)^{12} - 1 = 14.71\%$ <!-- unverified --> — well above the quoted 12%. (The source's keystroke line prints 29.33; take 29.23, the figure its own calculation produced.)

## Links

- [[Disguised Interest Rate]] — prerequisite-for: names the family of devices whose effective rates this note computes.
- [[Uniform Series Present Value Factor]] — prerequisite-for: every solution here is that factor read backwards for the rate.
- [[Constant Payment Loan]] — extends: a disguised loan is priced by comparing it to the honest constant payment loan with the same payments.
- [[Compounding Frequency]] — see-also: supplies the $m$ that turns an actuarial rate into an APR and then into an effective rate.

## Cards

```card
type: basic
id: L1-LOAN-06a-01
Q: On a discount loan, what two amounts differ, and which one sets the payment?
A: The amount received differs from the face amount: the borrower receives $L_0(1 - r^d n)$ but the payment is $L_0/mn$, sized on the full face amount. Interest is taken out of the cheque at the front while repayment proceeds as though nothing had been deducted.
```

```card
type: cloze
id: L1-LOAN-06a-02
Text: A disguised interest rate loan raises the borrower's true cost by methods other than {{c1::increasing the stated interest rate}}, and every such method pushes the effective rate {{c2::above}} the stated rate.
```

```card
type: cloze
id: L1-LOAN-06a-03
Text: For a points-added loan, the true rate is found from $US_0(r^f/m, mn)$ equal to the stated-rate factor divided by {{c1::(1 + p)}}.
```

```card
type: explain
id: L1-LOAN-06a-04
Q: Explain the general procedure for finding the effective rate on any disguised interest rate loan, and why the stated rate is not the answer.
A: Find the payment the borrower actually makes and the cash the borrower actually receives, then solve for the periodic rate at which that payment stream repays that smaller amount — in a spreadsheet, `RATE` with the term, the payment and the present value. Multiply the periodic rate by $m$ for the APR and compound it $m$ times for the effective rate. The stated rate is not the answer because it is applied to a face amount the borrower never had the full use of, so it understates the cost of the money actually borrowed.
```

```card
type: calc
id: L1-LOAN-06a-05
Q: A $10,000 two-year monthly loan has $2,500 deducted up front for interest. Find the factor to key into RATE, and state the resulting APR and effective rate.
A: Payment is $10,000/24 = $416.67 and the stated rate is $2,500/((2)($10,000)) = 12.5%. The factor is $mn(1 - r^d n) = 24[1 - (.125)(2)] = 18.000$. RATE(24, -1, 18) gives 2.44% monthly, so the APR is 29.3% and the effective rate is $(1.0244)^{12} - 1 = 33.55\%$ <!-- unverified -->.
```

## Navigation

<!-- generated by `textbook index`; do not edit -->
- ← Previous: [[L1-LOAN-05a|L1-LOAN-05a · Learn how to find break-even points for refinancing…]]
- ↑ Section: [[L1-LOAN-06|L1-LOAN-06 · Disguised Interest Rates and Effective Interest Rates]]

Cards: `tag:L1-LOAN-06a`

Status: `INPUT[inlineSelect(option(draft), option(reviewed)):status]`
