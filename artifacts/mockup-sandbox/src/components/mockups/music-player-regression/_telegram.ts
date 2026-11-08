/** Fixture only: never Telegram authentication, API calls or native side effects. */
export const haptic = (_kind: string) => {};
export const getRoomReference = () => 'isolated-regression-room';
export const getWebApp = () => null;
