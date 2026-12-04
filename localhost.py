#!/usr/bin/env python3
"""Start the website and member chat together through Uvicorn."""
import os
from app import create_app


def main():
    from surf_chat import attach_chat
    import uvicorn
    host=os.environ.get('SURF_BIND_HOST','127.0.0.1')
    port=int(os.environ.get('PORT','8000'))
    os.environ.setdefault('CHAT_SITE_ORIGIN',f'http://{host}:{port}')
    application=attach_chat(create_app())
    print(f'Surf Robotics: http://{host}:{port}',flush=True)
    print(f'Member chat: http://{host}:{port}/chat/',flush=True)
    uvicorn.run(application,host=host,port=port,workers=1)


if __name__=='__main__':
    main()
