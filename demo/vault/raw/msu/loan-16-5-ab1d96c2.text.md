# PVs of Special Loans

Loans and credit (one’s borrowing capacity) make possible a modern economy and successful firms. Sometimes sellers offer special loan arrangements to encourage the potential buyers to purchase their products. These may include concessionary interest rate loans, skip payment loans, skip principal payment loans, variable interest rate loans, and balloon payment loans. Other times firms may want to expand their investment base and need to refinance their loans, or decreases in interest rates may provide them an incentive to refinance. Fortunately, all of these special loans can be analyzed using PV models developed earlier. We consider the benefits and costs of several special loans in what follows.

Concessionary interest rate loans. Assume that Jane Doe’s IRR = r is 10%. Recall that an IRR is the opportunity cost of the defender and is the appropriate rate to use when discounting investment cash flow. Jane is considering an investment loan for $50,000 to be repaid in monthly installments over 15 years (mn = 180). The APR for the loan is 7%, while the actuarial rate is 7% / 12 = .58%.

To find Jane’s NPV for this loan, we first determine her loan payment A. This we can do using the Excel function PMT(rate,nper,PV,,0) = PMT(.58,180,$50,000,,0). The payment A for this loan is: $449.41.

The next step is to treat the loan payment as a cash flow in an investment problem and discount the payments using the borrower’s IRR = r of 10%, or the borrower’s actuarial opportunity cost rate of 10%/12=.83%. Using equation (16.3), we find:

(16.18)

$$ \begin{aligned} & PV = \dfrac {A}{\left(1+ \dfrac{r^f}{m}\right)} + \dfrac {A}{\left(1+ \dfrac{r^f}{m}\right)^2} + \cdots + \dfrac {A}{\left(1+ \dfrac{r^f}{m}\right)^{mn}}\\ & = AUS_0\left(\dfrac{r^f}{m}, mn\right) = \$449.41\, US_0(.83,180) = \$41,916.34 \end{aligned} $$

Some interpretation of the above results may be helpful. The first important fact is that the borrower’s IRR(r = 10%) was more than the interest rate on the loan (rf = 7%). Therefore the borrower can borrow at a rate less than what she will earn by investing the loan. The borrower’s actual cost of the loan, what is paid back after adjusting for what the loan earns as an investment, is $41,916.34, not $50,000. Another way to express this result is that present value of the loan was $41,916.34. The Net Present Value (NPV) of the $50,000 loan is:

(16.19)

$$ \begin{aligned} NPV(\$50,000 \, loan) & = \$50,000- \$41,916.34 \\ & = \$8,083.66 \end{aligned} $$

In other words, the borrower received in the form of a loan $50,000 in present value dollars. What the borrower paid back in present value dollars was $41,916.34. The difference—the NPV—was $8,083.66.

Refinancing a Constant Payment Loan. A common financial transaction is the refinancing of a constant payment loan. What complicates this transaction is loan closing costs or points charged as a percentage of the loan required to close. If the current interest rate is less than one’s interest rate on the existing loan, a reasonable borrower would prefer to refinance. What if refinancing requires a fee, percentage points charged as a percentage of the new loan, to be paid at the loan closing? We want to know what the borrower can afford to pay as a refinancing cost, or points of the loan to break even. Finding break-even points is what we do next. We will use as our starting point the numbers introduced into the previous example.

The refinance problem is clearly an NPV problem. Its solution requires that we identify which is the defending and which is the challenging investment. The defender in this case is the loan the borrower now holds. The challenger is the new loan with its reduced interest rate and points charged to close the loan. What the borrower will earn on the loan is not relevant here because we assume that those earnings will be the same regardless of whether they are financed with the new loan or continue to be financed with the old loan.

To solve this problem, we recognize that if the PV of loan payments on the new loan plus points charged to close the loan is the same as the PV of loan payments on the old loan (and ignoring taxes), points charged are break-even. So using equation (16.8), we find break-even points charged to refinance as:

(16.20a)

$$ A = \dfrac{L_0 +pL_0}{US_0\Big(\dfrac{r^N}{m}, mn\Big)} $$

where pL0 is the cost the borrower pays to refinance the loan, p percent of the new loan must be paid as a refinance cost, and rN is the interest rate on the new loan. The loan payment on the old loan is:

(16.20b)

$$ A = \dfrac{L_0}{US_0\Big(\dfrac{r^O}{m}, mn\Big)} $$

where rO is the interest rate on the old or original loan. Finally, equating equation (16.20a) to (16.20b) and solving for p, we find the break-even points to refinance the loan; that is, we find the percentage of the loan p that could be paid as a refinancing charge by the borrower to obtain a loan with a lower interest rate and still break-even. The formula for p is:

(16.21)

$$ p = \dfrac{US_0\Big(\dfrac{r^N}{mv}, mn\Big)}{US_0\Big(\dfrac{r^O}{m}, mn\Big)} -1 $$

To illustrate, let rO = 8%, rN = 6%, and let mn = 180. We first solve for p using Excel:

(16.22)

$$ US_0 \Big(\dfrac{r^O}{m},mn\Big) = US_0 \Big(\dfrac{8\%}{12},180\Big) $$

by keying in PV(rate,nper,PMT,,0) = PV(.66,180,1,,0) and find:

(16.23)

$$ US_0 \Big(\dfrac{8\%}{12},180\Big) = \$105.15 $$

We follow the same procedures to find:

(16.24)

$$ US_0 \Big(\dfrac{r^N}{m},mn\Big) = US_0 \Big(\dfrac{6\%}{12},180\Big) = \$118.50 $$

Finally, we find p by making the appropriate substitutions into equation (16.21):

(16.25)

$$ p = \dfrac {US_0\Big(\dfrac{r^N}{m}, mn\Big) }{US_0\Big(\dfrac{r^O}{m}, mn\Big) }-1 = \dfrac{118.50}{105.15}-1 = 13\% $$

So what have we learned? We learned that we could afford to pay 13% of the loan as a closing fee to acquire the same loan at a lower interest rate and still be as well off as we would have been keeping the old loan.

A variation of the problem would be the following: Suppose that we knew what points would be charged to refinance the loan, and we wanted to know what APR would be required to be indifferent between the new and old loan. In other words, we want to find the break-even rN given that we know p, the points charged to refinance the loan. The solution is found by rearranging equation (16.9) so that:

(16.26)

$$ US_0\Big(\dfrac{r^N}{m}, mn\Big) = (1+p)US_0\Big(\dfrac{r^O}{m}, mn\Big) $$

To illustrate, suppose that p is known to be 10%, and the conditions attached to the old loan are as before, so that:

(16.27)

$$ (1+p)US_0\Big(\dfrac{r^O}{m}, mn\Big) = (1.1)(105.15)= \$115.67 $$

To find the break-even APR on the new loan we equate:

(16.28)

$$ US_0\Big(\dfrac{r^N}{m}, mn\Big) = (1+p)US_0\Big(\dfrac{r^O}{m}, mn\Big) = \$115.67 $$

We now solve this problem using Excel RATE function:

(16.29)

$$ RATE(nper,pmt,PV,,0) = RATE(180,1, -115.67,,0) = 53\% $$

Displayed is the break-even actuarial rate, .53, which when multiplied by 12 equals the break-even loan rate of 6.38%. Compared with our earlier results, if points paid to refinance the loan were reduced from 13% to 10%, the borrower could afford to pay 6.38% on the new loan and still break even.

Consider another example with p = 15% in the previous example. First equate:

(16.30)

$$ US_0\Big(\dfrac{r^N}{m}, mn\Big) = (1+p)US_0\Big(\dfrac{r^O}{m}, mn\Big) = (1.15)(105.15) = \$120.92 $$

To find the corresponding interest rate for US0(rN/12, 180) = $120.92, we key into Excel’s RATE function:

(16.31)

$$ RATE(nper,pmt.PV,,0) = RATE(180, -1,120.92,, 0) = 47\% $$

The answer displayed is: .47 which, when multiplied by 12, equals the break-even loan rate of 5.69%. Before, a new interest rate of rN = 6% corresponded to break-even points of 13%. If points charged were 15% instead of 13%, the new interest rate would need to equal 5.69% to be indifferent between continuing with the old loan versus paying closing costs and taking out a new loan.

Practical refinance problems facing agricultural firms. Agricultural firms in particular face cash receipts variability. This means that firm’s liquidity measures such as the current ratio (CT) or the times-interest-earned (TIE) ratio may also face significant variability over time making mortgage payments problematic. And sometimes, the original mortgage for an investment was written for a much shorter period than the investment’s productive life. Whatever the case, liquidity concerns may require the firm to renegotiate the terms of their loans with their lenders. To illustrate, consider the payment calculated in Example 16.2. In this case the required payment was found to equal $111.22. Suppose the lender were willing to increase the term of the loan by 12 monthly payments. What would be the new loan payment? Resolving the Excel PMT function returns:

(16.32)

$$ PMT(rate,nper,PV,, 0 ) = PMT(.01, 72, 5000,, 0) = \$97.75 $$

The solution is the loan payment that will retire a loan of $5,000 with 72 payments rather than 60 payments at an actuarial rate of 1%. The loan payment is reduced from $111.22 to $97.75.

## Supplemental Materials

The refinancing problem described in this chapter can be more complicated. What if not only the new and old APR loan rate were different but also the term and the amount refinanced? Let rO and rN equal the APR on the old and new loans respectively. Let’s assume that the new loan included not only the refinanced loan L0 but also an additional amount equal to $\Delta$ L0. Also assume that the term on the old loan is mnO compared to the term on the new loan, mnN. We want to know if the borrower should refinance. The IRR used for calculating the NPVs for the new and old loans is r.

Recall that if the IRR is also the reinvestment rate, then an investment’s NPV is not affected by changing its size and term. Therefore, we can determine if the borrower should refinance by comparing the NPVs on the old and new (refinanced) loan.

Assume for the moment that we know the points charged to refinance a loan and we want to know our loan payment for the refinanced loan. Using the notation already defined, we solve the problem by revising equation (16.21a) and write the revised equation as:

(16.i)

$$ A^N = \dfrac {(L_0 + \Delta L_0)(1+p)}{US_0\left(\dfrac{r^N}{m}, mn^O\right)} $$

The loan payment for the original (old) loan, for which there are no points charged, can be written as:

(16.ii)

$$ A^O = \dfrac{L}{US_0\left(\dfrac{r^O}{m}, mn^O\right)} $$

At this point,we make a critical assumption; namely, that funds are reinvested at the defender’s IRR, which allows us to write the NPVs for the new and old loans as:

(16.iii)

$$ NPV^N = L_0 + \Delta L_0 - A^NUS_0\left(\dfrac{r}{m}, mn^N\right) $$

and

(16.iv)

$$ NPV^0 = L_0 - A^O US_0\left(\dfrac{r}{m}, mn^O\right) $$

If the points charged make the two loans equal in NPV, then we can equate equations (16.iii) and (16.iv) and solve for the break-even points:

(16.v)

$$ p = \left[ \dfrac{\gamma}{1+\gamma} + \dfrac{1}{1+\gamma} \dfrac{US_0\left(\dfrac{r}{m}, mn^O\right)}{US_0\left(\dfrac{r^O}{m}, mn^O\right)}\right] \left[ \dfrac{US_0\left(\dfrac{r^N}{m}, mn^O\right)}{US_0\left(\dfrac{r}{m}, mn^O\right)}\right] - 1 $$

Where $\gamma = \delta L_0$ . Note that if $\gamma = 0$ and nO = nN, equation (16.v) reduces to equation (16.22). Therefore, equation (16.v) allows us to find break-even points in general, even if the interest rates, term, and size of the refinanced loans are different compared to the loan being refinanced.
