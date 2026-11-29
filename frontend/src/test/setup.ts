import { afterEach } from 'vitest';
import { cleanup } from '@testing-library/react';

// vitest runs with globals disabled, so RTL cannot auto-register cleanup.
afterEach(() => {
  cleanup();
});
