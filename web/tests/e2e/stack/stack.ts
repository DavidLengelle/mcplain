export const STACK_PROJECT = "mcplain-stack";
export const STACK_WEB_PORT = 3410;
export const STACK_MAILPIT_PORT = 8425;
export const STACK_SITE = `http://127.0.0.1:${STACK_WEB_PORT}`;
export const STACK_MAILPIT = `http://127.0.0.1:${STACK_MAILPIT_PORT}`;

export function stackEnvFile(): string {
  const project = process.env.MCPLAIN_STACK_PROJECT;
  const envFile = process.env.MCPLAIN_STACK_ENV_FILE;
  if (project !== STACK_PROJECT || envFile === undefined || envFile === "") {
    throw new Error(
      `run the stack tests with "pnpm test:stack": it builds, tests and destroys the throwaway stack ${STACK_PROJECT}, never the development stack`,
    );
  }
  return envFile;
}
