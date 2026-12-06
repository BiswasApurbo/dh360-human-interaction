/**
 * The registration and authorization dialogs show an animated face guide instead of
 * the robot's camera. The camera stream crosses a route that carries only about
 * 15-30 kB/s, which is too little for a smooth picture.
 *
 * Set this to true to bring the live camera feed back. The version that has it is
 * also saved as the git tag `live-feed-v1`.
 */
export const LIVE_CAMERA_PREVIEW = false as boolean;
