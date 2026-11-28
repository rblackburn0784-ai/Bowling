"""Restricted decoding of historical Python Random RNG snapshots.

The saved format remains the same so that older in-progress matches can resume.
Never allow pickle to construct global objects or call arbitrary functions.
"""
import base64
import binascii
import io
import math
import pickle

MAX_ENCODED_LENGTH = 18000
MAX_DECODED_LENGTH = 13500

class _StateOnlyUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        raise ValueError('Unsafe RNG snapshot: pickle globals are forbidden')

    def persistent_load(self, pid):
        raise ValueError('Unsafe RNG snapshot: persistent references are forbidden')


def restore_rng_state(encoded):
    """Decode the historical RNG state while rejecting executable payloads.

    The Mersenne Twister state must be (version, 625 integers, gaussian cache).
    Invalid snapshots are rejected rather than silently resetting the RNG.
    """
    if not isinstance(encoded, str) or len(encoded) > MAX_ENCODED_LENGTH:
        raise ValueError('Invalid RNG snapshot length')
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError('Invalid RNG snapshot encoding') from exc
    if not data or len(data) > MAX_DECODED_LENGTH:
        raise ValueError('Invalid RNG snapshot size')
    try:
        state = _StateOnlyUnpickler(io.BytesIO(data)).load()
    except (pickle.UnpicklingError, AttributeError, EOFError, ImportError, IndexError, TypeError, ValueError) as exc:
        raise ValueError('Invalid or unsafe RNG snapshot') from exc
    if not isinstance(state, tuple) or len(state) != 3:
        raise ValueError('Invalid RNG snapshot layout')
    version, mt, gaussian = state
    if type(version) is not int or version not in (2, 3):
        raise ValueError('Unsupported RNG state version')
    if not isinstance(mt, tuple) or len(mt) != 625 or any(type(x) is not int for x in mt):
        raise ValueError('Invalid RNG state vector')
    if not (0 <= mt[-1] <= 624):
        raise ValueError('Invalid RNG state index')
    if any(x < -(2**32) or x >= 2**32 for x in mt[:-1]):
        raise ValueError('Invalid RNG state element')
    if gaussian is not None and not (type(gaussian) in (int, float) and math.isfinite(gaussian)):
        raise ValueError('Invalid RNG gaussian cache')
    return state
