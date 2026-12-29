'use strict';

// Shortened versions of cards from demo/vault, with the exact source chunk for each.
const deck = [
  {
    id: 'L1-LOAN-04a-04',
    chunk: 'loan-16-4-47cc8616:0001:01',
    title: 'Amortisation',
    question: 'If the payment stays the same, why does more of it go towards the principal each month?',
    answer: 'Interest is charged on what you still owe. Each payment reduces that balance, so interest falls and more of the next payment goes towards principal. Check any row by adding the two amounts. The sum should equal the fixed payment.',
    passage: 'This is because the outstanding principal on which interest is charged decreases over the life of the loan. As interest decreases, more of the loan payment can be applied to the outstanding loan principal.'
  },
  {
    id: 'L1-LOAN-01a-01',
    chunk: 'loan-16-1-d8b31c52:0002:01',
    title: 'Interest rates',
    question: 'Which three interest rates does this chapter distinguish?',
    answer: 'The actuarial rate applies to one period. The annual percentage rate (APR) multiplies that rate by the number of periods in a year. The effective annual rate accounts for compounding.',
    passage: 'They are: (1) actuarial rate, compound rate, true rate, or periodic rate; (2) Annual Percentage Rate (APR), annual rate, or nominal rate; and (3) effective interest rate or effective annual rate.'
  },
  {
    id: 'L1-LOAN-02a-01',
    chunk: 'loan-16-2-f033b834:0001:01',
    title: 'Present value',
    question: 'What must the present value of all the payments equal, and which rate do you use?',
    answer: 'Discount each payment to the start of the loan at the rate per payment period. The sum of those present values equals the amount borrowed.',
    passage: 'The fundamental equality is that the sum of the loan payments discounted at the actuarial interest rate must equal the amount loaned.'
  }
];

const get = id => document.getElementById(id);
let queue;
let repeats;

function present() {
  get('session').hidden = !queue.length;
  get('complete').hidden = !!queue.length;
  if (!queue.length) {
    get('score').textContent = repeats ? 'You revisited ' + repeats + (repeats === 1 ? ' card.' : ' cards, counting repeats.') :
      'You marked every card as understood on the first pass.';
    document.querySelector('#complete h2').focus();
    return;
  }
  const card = queue[0];
  get('progress').textContent = card.title + ' · ' + queue.length + ' left';
  get('question').textContent = card.question;
  get('explanation').textContent = card.answer;
  get('answer').hidden = true;
  get('show').hidden = false;
  document.querySelector('details').open = false;
  document.querySelector('blockquote').textContent = card.passage;
  get('source').textContent = 'Chapter 16 · ' + card.title + ' · Card ' + card.id;
}

function restart() {
  queue = [...deck];
  repeats = 0;
  present();
}

get('show').onclick = () => {
  get('show').hidden = true;
  get('answer').hidden = false;
  document.querySelector('summary').focus({ preventScroll: true });
};
get('repeat').onclick = () => {
  repeats++;
  queue.push(queue.shift());
  present();
  get('question').focus();
};
get('next').onclick = () => {
  queue.shift();
  present();
  if (queue.length) get('question').focus();
};
get('reset').onclick = restart;
restart();
