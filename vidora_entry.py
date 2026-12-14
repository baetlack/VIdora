import sys


if len(sys.argv) > 1 and sys.argv[1] == "--vidora-yt-dlp":
    import yt_dlp

    del sys.argv[1]
    yt_dlp.main()
else:
    from vidora_qt import main

    sys.exit(main())
