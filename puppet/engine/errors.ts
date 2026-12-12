// Errors the engine reports to its caller: an Error with a protocol error code. protocol.ts turns
// one into {id, ok: false, error: {code, message}}, and a need_poses into {code, message, from}.
//
//   bad_request     the request line or its fields are malformed
//   unknown_op      the op is not one of the protocol's
//   bad_document    the document cannot be drawn as it is (named section and id in the message)
//   newer_document  the document's version is newer than the engine reads
//   unknown_doc     no open document has that doc string (never opened, closed or dropped)
//   bad_pose        the pose of a render is malformed
//   bad_texture     a texture file cannot be read, does not match its hash, or does not decode
//   too_large       a render size, a generated mesh or a sim's pose list is over the engine's limits
//   need_poses      a sim's poses start later than any state the engine holds; `from` is the frame
//                   they must start at
//   internal        a failure the engine did not expect (a bug); the message says what was thrown
export type ErrorCode = 'bad_request' | 'unknown_op' | 'bad_document' | 'newer_document' | 'unknown_doc' | 'bad_pose' |
  'bad_texture' | 'too_large' | 'need_poses' | 'internal';

export type EngineError = Error & { code: ErrorCode; from?: number };

export function engineError(code: ErrorCode, message: string): EngineError {
  const error = new Error(message) as EngineError;
  error.code = code;
  return error;
}

export function needPoses(from: number, message: string): EngineError {
  const error = engineError('need_poses', message);
  error.from = from;
  return error;
}

// The code an error carries, if it is a string (the engine modules give their errors codes such as
// 'bad_mesh' or 'bad_pose'); undefined otherwise.
export function codeOf(error: unknown): string | undefined {
  const code = typeof error === 'object' && error !== null ? (error as { code?: unknown }).code : undefined;
  return typeof code === 'string' ? code : undefined;
}

export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
