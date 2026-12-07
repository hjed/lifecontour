import { runGlobalTeardown } from '../../../tests/global-teardown';
import { workspaceEnv } from '../../../tests/e2e/utils/frontend-test-config';

describe('runGlobalTeardown', () => {
  const getDockerComposeCommand = jest.fn(() => 'docker compose');
  const execCommand = jest.fn<void, [string, string, NodeJS.ProcessEnv]>();
  const chdir = jest.fn();
  const logger = { log: jest.fn(), error: jest.fn() };

  function teardownWith(env: NodeJS.ProcessEnv): Promise<void> {
    return runGlobalTeardown({
      env,
      cwd: () => '/workspace/frontend',
      chdir,
      logger,
      getDockerComposeCommand,
      execCommand,
    });
  }

  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("takes down this workspace's compose project when cleanup is requested", async () => {
    const env: NodeJS.ProcessEnv = {
      NODE_ENV: 'test',
      CLEANUP_AFTER_TESTS: 'true',
    };

    await teardownWith(env);

    expect(chdir).toHaveBeenCalledWith('/workspace');
    expect(execCommand).toHaveBeenCalledTimes(1);
    expect(execCommand).toHaveBeenCalledWith(
      'docker compose --profile test --env-file .env.test down --volumes --remove-orphans',
      'Stopping and cleaning up Docker services',
      { ...env, ...workspaceEnv }
    );
  });

  it('takes down the compose project CI started, with the env CI gave it', async () => {
    const env: NodeJS.ProcessEnv = { NODE_ENV: 'test', CI: 'true' };

    await teardownWith(env);

    expect(execCommand).toHaveBeenCalledWith(
      'docker compose --profile test --env-file .env.test down --volumes --remove-orphans',
      'Stopping and cleaning up Docker services',
      env
    );
  });

  it('keeps local services running when cleanup is not requested', async () => {
    await teardownWith({ NODE_ENV: 'test' });

    expect(execCommand).not.toHaveBeenCalled();
  });
});
