// Waiting in a page that is served under the policy: Playwright's waitForFunction compiles its predicate with eval, which
// the policy forbids, so wait by polling evaluate, which does not. Same arguments after the target.
export const until = async (target, predicate, arg = null, { timeout = 30000 } = {}) => {
  for (const end = Date.now() + timeout; !(await target.evaluate(predicate, arg)); await new Promise((done) => setTimeout(done, 100))) {
    if (Date.now() > end) throw new Error(`timed out waiting for ${predicate}`);
  }
};
