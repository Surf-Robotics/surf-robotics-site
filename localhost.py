#!/usr/bin/env python3
"""Start the local Flask site through Waitress. Production uses wsgi:app."""
import os
from app import create_app


def main():
    application=create_app()
    from waitress import serve
    host=os.environ.get('SURF_BIND_HOST','127.0.0.1')
    port=int(os.environ.get('PORT','8000'))
    print(f'Surf Robotics: http://{host}:{port}',flush=True)
    serve(application,host=host,port=port,threads=4)


if __name__=='__main__':
    main()
