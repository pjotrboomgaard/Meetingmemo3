{ pkgs }:
{
  deps = [
    pkgs.gmp
    pkgs.xcodebuild
    pkgs.iana-etc
    pkgs.lsof
    pkgs.yakut
    pkgs.gdb
    pkgs.cacert
    pkgs.gitFull
    pkgs.rustc
    pkgs.libiconv
    pkgs.cargo
    pkgs.libffi
    pkgs.libsndfile
    pkgs.openssl
    pkgs.grpc
    pkgs.c-ares
    pkgs.zeromq
    pkgs.portaudio
    pkgs.libcxx
    pkgs.zlib
    pkgs.openjpeg
    pkgs.libxcrypt
    pkgs.libwebp
    pkgs.libtiff
    pkgs.libjpeg
    pkgs.libimagequant
    pkgs.lcms2
    pkgs.tk
    pkgs.tcl
    pkgs.qhull
    pkgs.pkg-config
    pkgs.gtk3
    pkgs.gobject-introspection
    pkgs.ghostscript
    pkgs.freetype
    pkgs.ffmpeg-full     # FFmpeg for audio file processing
    pkgs.cairo
    pkgs.chromedriver
    pkgs.glibcLocales

    # Key additions for psycopg2
    pkgs.postgresql      # Provides libpq + pg_config
    pkgs.gcc             # C compiler for building from source

    # Additional Dependencies
    pkgs.python39Full    # Python 3.9 for the Flask backend
    pkgs.nodejs          # Node.js for React frontend build and dependencies
  ];
}
