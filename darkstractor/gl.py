# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Lo mínimo de OpenGL 1.1 y WGL para dibujar dentro de una ventana de Tk.

Solo biblioteca estándar: ``ctypes`` sobre ``user32``, ``gdi32`` y
``opengl32``, que trae cualquier Windows. El contexto se crea sobre el HWND
de un ``tk.Frame``: ``GetDC``, ``ChoosePixelFormat`` y ``SetPixelFormat``
(que solo se puede llamar una vez por ventana), ``wglCreateContext`` y
``wglMakeCurrent``. Se dibuja con el búfer doble y ``SwapBuffers``.

OpenGL 1.1 es lo que exporta ``opengl32.dll`` directamente, también con el
rasterizador por software de Microsoft (``GDI Generic``) que queda cuando no
hay controlador de vídeo. Lo posterior, como ``glCompressedTexImage2D``
(OpenGL 1.3), solo se alcanza con ``wglGetProcAddress`` y un contexto activo.

Los valores de las constantes son los de la especificación: se comprobaron
contra el ``GL.h`` del Windows SDK y el registro de Khronos (ver CREDITS.md).
"""

from __future__ import annotations

import ctypes
import sys

from .errors import DarkstractorError
from .i18n import t

GL_POINTS = 0x0000
GL_LINES = 0x0001
GL_TRIANGLES = 0x0004
GL_UNSIGNED_BYTE = 0x1401
GL_UNSIGNED_SHORT = 0x1403
GL_FLOAT = 0x1406
GL_COLOR_BUFFER_BIT = 0x00004000
GL_DEPTH_BUFFER_BIT = 0x00000100
GL_VERTEX_ARRAY = 0x8074
GL_NORMAL_ARRAY = 0x8075
GL_COLOR_ARRAY = 0x8076
GL_TEXTURE_COORD_ARRAY = 0x8078
GL_DEPTH_TEST = 0x0B71
GL_LEQUAL = 0x0203
GL_LIGHTING = 0x0B50
GL_LIGHT0 = 0x4000
GL_POSITION = 0x1203
GL_AMBIENT = 0x1200
GL_DIFFUSE = 0x1201
GL_LIGHT_MODEL_AMBIENT = 0x0B53
GL_LIGHT_MODEL_TWO_SIDE = 0x0B52
GL_COLOR_MATERIAL = 0x0B57
GL_AMBIENT_AND_DIFFUSE = 0x1602
GL_FRONT_AND_BACK = 0x0408
GL_NORMALIZE = 0x0BA1
GL_CW = 0x0900
GL_SMOOTH = 0x1D01
GL_PROJECTION = 0x1701
GL_MODELVIEW = 0x1700
GL_MODELVIEW_MATRIX = 0x0BA6
GL_PROJECTION_MATRIX = 0x0BA7
GL_LINE = 0x1B01
GL_FILL = 0x1B02
GL_POINT_SMOOTH = 0x0B10
GL_LINE_SMOOTH = 0x0B20
GL_TEXTURE_2D = 0x0DE1
GL_RGB = 0x1907
GL_RGBA = 0x1908
GL_TEXTURE_MIN_FILTER = 0x2801
GL_TEXTURE_MAG_FILTER = 0x2800
GL_TEXTURE_WRAP_S = 0x2802
GL_TEXTURE_WRAP_T = 0x2803
GL_LINEAR = 0x2601
GL_REPEAT = 0x2901
GL_TEXTURE_ENV = 0x2300
GL_TEXTURE_ENV_MODE = 0x2200
GL_MODULATE = 0x2100
GL_UNPACK_ALIGNMENT = 0x0CF5
GL_PACK_ALIGNMENT = 0x0D05
GL_ALPHA_TEST = 0x0BC0
GL_GREATER = 0x0204
GL_BLEND = 0x0BE2
GL_SRC_ALPHA = 0x0302
GL_ONE_MINUS_SRC_ALPHA = 0x0303
GL_MAX_TEXTURE_SIZE = 0x0D33
GL_VENDOR = 0x1F00
GL_RENDERER = 0x1F01
GL_VERSION = 0x1F02
GL_EXTENSIONS = 0x1F03
GL_COMPILE = 0x1300
GL_NO_ERROR = 0
#: De EXT_texture_compression_s3tc.
GL_COMPRESSED_RGB_S3TC_DXT1_EXT = 0x83F0
GL_COMPRESSED_RGBA_S3TC_DXT1_EXT = 0x83F1
GL_COMPRESSED_RGBA_S3TC_DXT3_EXT = 0x83F2
GL_COMPRESSED_RGBA_S3TC_DXT5_EXT = 0x83F3

_PFD_DOUBLEBUFFER = 0x00000001
_PFD_DRAW_TO_WINDOW = 0x00000004
_PFD_SUPPORT_OPENGL = 0x00000020
_PFD_TYPE_RGBA = 0
_PFD_MAIN_PLANE = 0

_FW_NORMAL = 400
_DEFAULT_CHARSET = 1
#: Letras de las que `Context.letters` hace un mapa de bits: las de ASCII.
_LETTERS = 128

#: Nombre que da Microsoft a su OpenGL por software.
SOFTWARE_RENDERER = "GDI Generic"


class GLUnavailable(DarkstractorError):
    """No hay forma de dibujar con OpenGL en este equipo o en esta ventana."""


class PIXELFORMATDESCRIPTOR(ctypes.Structure):
    _fields_ = [
        ("nSize", ctypes.c_ushort),
        ("nVersion", ctypes.c_ushort),
        ("dwFlags", ctypes.c_uint32),
        ("iPixelType", ctypes.c_ubyte),
        ("cColorBits", ctypes.c_ubyte),
        ("cRedBits", ctypes.c_ubyte),
        ("cRedShift", ctypes.c_ubyte),
        ("cGreenBits", ctypes.c_ubyte),
        ("cGreenShift", ctypes.c_ubyte),
        ("cBlueBits", ctypes.c_ubyte),
        ("cBlueShift", ctypes.c_ubyte),
        ("cAlphaBits", ctypes.c_ubyte),
        ("cAlphaShift", ctypes.c_ubyte),
        ("cAccumBits", ctypes.c_ubyte),
        ("cAccumRedBits", ctypes.c_ubyte),
        ("cAccumGreenBits", ctypes.c_ubyte),
        ("cAccumBlueBits", ctypes.c_ubyte),
        ("cAccumAlphaBits", ctypes.c_ubyte),
        ("cDepthBits", ctypes.c_ubyte),
        ("cStencilBits", ctypes.c_ubyte),
        ("cAuxBuffers", ctypes.c_ubyte),
        ("iLayerType", ctypes.c_ubyte),
        ("bReserved", ctypes.c_ubyte),
        ("dwLayerMask", ctypes.c_uint32),
        ("dwVisibleMask", ctypes.c_uint32),
        ("dwDamageMask", ctypes.c_uint32),
    ]


_enum = ctypes.c_uint
_int = ctypes.c_int
_float = ctypes.c_float
_double = ctypes.c_double
_pointer = ctypes.c_void_p

#: Prototipos de OpenGL 1.1: nombre, tipo devuelto y argumentos.
_GL_FUNCTIONS = {
    "glAlphaFunc": (None, _enum, _float),
    "glBindTexture": (None, _enum, ctypes.c_uint),
    "glBlendFunc": (None, _enum, _enum),
    "glCallList": (None, ctypes.c_uint),
    "glCallLists": (None, _int, _enum, _pointer),
    "glClear": (None, ctypes.c_uint),
    "glClearColor": (None, _float, _float, _float, _float),
    "glColor3f": (None, _float, _float, _float),
    "glColor4f": (None, _float, _float, _float, _float),
    "glColorMaterial": (None, _enum, _enum),
    "glColorPointer": (None, _int, _enum, _int, _pointer),
    "glDeleteLists": (None, ctypes.c_uint, _int),
    "glDeleteTextures": (None, _int, ctypes.POINTER(ctypes.c_uint)),
    "glDepthFunc": (None, _enum),
    "glDisable": (None, _enum),
    "glDisableClientState": (None, _enum),
    "glDrawArrays": (None, _enum, _int, _int),
    "glDrawElements": (None, _enum, _int, _enum, _pointer),
    "glEnable": (None, _enum),
    "glEnableClientState": (None, _enum),
    "glEndList": (None,),
    "glFinish": (None,),
    "glFrontFace": (None, _enum),
    "glFrustum": (None, _double, _double, _double, _double, _double, _double),
    "glGenLists": (ctypes.c_uint, _int),
    "glGenTextures": (None, _int, ctypes.POINTER(ctypes.c_uint)),
    "glGetError": (_enum,),
    "glGetFloatv": (None, _enum, ctypes.POINTER(_float)),
    "glGetIntegerv": (None, _enum, ctypes.POINTER(_int)),
    "glGetString": (ctypes.c_char_p, _enum),
    "glLightModelfv": (None, _enum, ctypes.POINTER(_float)),
    "glLightModeli": (None, _enum, _int),
    "glLightfv": (None, _enum, _enum, ctypes.POINTER(_float)),
    "glLineWidth": (None, _float),
    "glListBase": (None, ctypes.c_uint),
    "glLoadIdentity": (None,),
    "glMatrixMode": (None, _enum),
    "glMultMatrixf": (None, ctypes.POINTER(_float)),
    "glNewList": (None, ctypes.c_uint, _enum),
    "glNormalPointer": (None, _enum, _int, _pointer),
    "glOrtho": (None, _double, _double, _double, _double, _double, _double),
    "glPixelStorei": (None, _enum, _int),
    "glPointSize": (None, _float),
    "glPolygonMode": (None, _enum, _enum),
    "glPopMatrix": (None,),
    "glPushMatrix": (None,),
    "glRasterPos2f": (None, _float, _float),
    "glReadPixels": (None, _int, _int, _int, _int, _enum, _enum, _pointer),
    "glRectf": (None, _float, _float, _float, _float),
    "glRotatef": (None, _float, _float, _float, _float),
    "glShadeModel": (None, _enum),
    "glTexCoordPointer": (None, _int, _enum, _int, _pointer),
    "glTexEnvi": (None, _enum, _enum, _int),
    "glTexImage2D": (None, _enum, _int, _int, _int, _int, _int, _enum, _enum, _pointer),
    "glTexParameteri": (None, _enum, _enum, _int),
    "glTranslatef": (None, _float, _float, _float),
    "glVertexPointer": (None, _int, _enum, _int, _pointer),
    "glViewport": (None, _int, _int, _int, _int),
}

#: ``glCompressedTexImage2D`` y su nombre en ARB_texture_compression.
_COMPRESSED_TEX_IMAGE = ctypes.WINFUNCTYPE(
    None, _enum, _int, _enum, _int, _int, _int, _int, _pointer
) if sys.platform == "win32" else None


class Library:
    """Las tres DLL con sus prototipos ya declarados, cargadas una sola vez."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise GLUnavailable(t("error.gl_platform"))
        try:
            self.user32 = ctypes.WinDLL("user32", use_last_error=True)
            self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
            self.opengl32 = ctypes.WinDLL("opengl32", use_last_error=True)
        except OSError as error:
            raise GLUnavailable(t("error.gl_library", error=error)) from error
        self.GetDC = self._bind(self.user32, "GetDC", _pointer, _pointer)
        self.ReleaseDC = self._bind(self.user32, "ReleaseDC", _int, _pointer, _pointer)
        self.ChoosePixelFormat = self._bind(
            self.gdi32, "ChoosePixelFormat", _int, _pointer, ctypes.POINTER(PIXELFORMATDESCRIPTOR)
        )
        self.SetPixelFormat = self._bind(
            self.gdi32, "SetPixelFormat", _int, _pointer, _int, ctypes.POINTER(PIXELFORMATDESCRIPTOR)
        )
        self.SwapBuffers = self._bind(self.gdi32, "SwapBuffers", _int, _pointer)
        self.wglCreateContext = self._bind(self.opengl32, "wglCreateContext", _pointer, _pointer)
        self.wglDeleteContext = self._bind(self.opengl32, "wglDeleteContext", _int, _pointer)
        self.wglMakeCurrent = self._bind(self.opengl32, "wglMakeCurrent", _int, _pointer, _pointer)
        self.wglGetProcAddress = self._bind(self.opengl32, "wglGetProcAddress", _pointer, ctypes.c_char_p)
        self.CreateFontW = self._bind(
            self.gdi32, "CreateFontW", _pointer, *[_int] * 5, *[ctypes.c_uint32] * 8, ctypes.c_wchar_p
        )
        self.SelectObject = self._bind(self.gdi32, "SelectObject", _pointer, _pointer, _pointer)
        self.DeleteObject = self._bind(self.gdi32, "DeleteObject", _int, _pointer)
        self.wglUseFontBitmapsW = self._bind(
            self.opengl32, "wglUseFontBitmapsW", _int, _pointer, *[ctypes.c_uint32] * 3
        )
        for name, (result, *arguments) in _GL_FUNCTIONS.items():
            setattr(self, name, self._bind(self.opengl32, name, result, *arguments))

    @staticmethod
    def _bind(dll, name: str, result, *arguments):
        try:
            function = getattr(dll, name)
        except AttributeError as error:
            raise GLUnavailable(t("error.gl_library", error=error)) from error
        function.restype = result
        function.argtypes = arguments
        return function


_library: Library | None = None


def library() -> Library:
    global _library
    if _library is None:
        _library = Library()
    return _library


def last_error() -> str:
    code = ctypes.get_last_error()
    return f"{code}: {ctypes.FormatError(code).strip()}" if code else "0"


def floats(*values: float):
    """Array de ``GLfloat`` para las funciones que piden un puntero."""
    return (ctypes.c_float * len(values))(*values)


def address(data: bytes) -> int:
    """Dirección de los bytes, sin copiarlos: hay que mantener vivo el objeto."""
    return ctypes.cast(ctypes.c_char_p(data), ctypes.c_void_p).value or 0


class Context:
    """Contexto de OpenGL sobre una ventana nativa, activo al crearse."""

    def __init__(self, hwnd: int) -> None:
        self.gl = library()
        self.hwnd = hwnd
        self.hdc = self.gl.GetDC(hwnd)
        if not self.hdc:
            raise GLUnavailable(t("error.gl_pixel_format", error=last_error()))
        self.hglrc = None
        try:
            descriptor = PIXELFORMATDESCRIPTOR()
            descriptor.nSize = ctypes.sizeof(PIXELFORMATDESCRIPTOR)
            descriptor.nVersion = 1
            descriptor.dwFlags = _PFD_DRAW_TO_WINDOW | _PFD_SUPPORT_OPENGL | _PFD_DOUBLEBUFFER
            descriptor.iPixelType = _PFD_TYPE_RGBA
            descriptor.cColorBits = 32
            descriptor.cDepthBits = 24
            descriptor.iLayerType = _PFD_MAIN_PLANE
            chosen = self.gl.ChoosePixelFormat(self.hdc, ctypes.byref(descriptor))
            if not chosen or not self.gl.SetPixelFormat(self.hdc, chosen, ctypes.byref(descriptor)):
                raise GLUnavailable(t("error.gl_pixel_format", error=last_error()))
            self.hglrc = self.gl.wglCreateContext(self.hdc)
            if not self.hglrc:
                raise GLUnavailable(t("error.gl_context", error=last_error()))
            if not self.gl.wglMakeCurrent(self.hdc, self.hglrc):
                raise GLUnavailable(t("error.gl_context", error=last_error()))
        except BaseException:
            self.release()
            raise
        self.vendor = self._string(GL_VENDOR)
        self.renderer = self._string(GL_RENDERER)
        self.version = self._string(GL_VERSION)
        self.extensions = frozenset(self._string(GL_EXTENSIONS).split())

    def _string(self, name: int) -> str:
        value = self.gl.glGetString(name)
        return value.decode("ascii", "replace") if value else ""

    @property
    def software(self) -> bool:
        return self.renderer == SOFTWARE_RENDERER

    def make_current(self) -> bool:
        return bool(self.hglrc) and bool(self.gl.wglMakeCurrent(self.hdc, self.hglrc))

    def swap(self) -> None:
        self.gl.SwapBuffers(self.hdc)

    def procedure(self, *names: str) -> int | None:
        """Dirección de una función posterior a 1.1, o ``None`` si no está.

        Algunos controladores devuelven 1, 2, 3 o -1 en lugar de NULL.
        """
        for name in names:
            found = self.gl.wglGetProcAddress(name.encode("ascii"))
            if found and found not in (1, 2, 3, ctypes.c_void_p(-1).value):
                return found
        return None

    def compressed_tex_image_2d(self):
        """``glCompressedTexImage2D`` si el controlador la ofrece, si no ``None``."""
        found = self.procedure("glCompressedTexImage2D", "glCompressedTexImage2DARB")
        return _COMPRESSED_TEX_IMAGE(found) if found and _COMPRESSED_TEX_IMAGE else None

    def letters(self, family: str, pixels: int) -> int:
        """Una fuente de Windows lista para escribir con ella en la vista.

        Hace una *display list* con el mapa de bits de cada letra ASCII. Con el
        número que devuelve en ``glListBase``, el código de cada letra es el de
        su lista, y ``glCallLists`` escribe un texto entero. Es 0 si no se pudo.
        """
        base = self.gl.glGenLists(_LETTERS)
        if not base:
            return 0
        font = self.gl.CreateFontW(
            -pixels, 0, 0, 0, _FW_NORMAL, 0, 0, 0, _DEFAULT_CHARSET, 0, 0, 0, 0, family
        )
        previous = self.gl.SelectObject(self.hdc, font)
        done = self.gl.wglUseFontBitmapsW(self.hdc, 0, _LETTERS, base)
        self.gl.SelectObject(self.hdc, previous)
        self.gl.DeleteObject(font)
        return base if done else 0

    def release(self) -> None:
        if self.hglrc:
            self.gl.wglMakeCurrent(None, None)
            self.gl.wglDeleteContext(self.hglrc)
            self.hglrc = None
        if self.hdc:
            self.gl.ReleaseDC(self.hwnd, self.hdc)
            self.hdc = None
