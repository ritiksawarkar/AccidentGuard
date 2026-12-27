from datetime import timedelta
from livekit import api
from livekit.api.twirp_client import TwirpError
from app.config import settings


class LiveKitService:
    def check(self):
        if not (settings.LIVEKIT_API_KEY and settings.LIVEKIT_API_SECRET and
                settings.LIVEKIT_URL.startswith("wss://")):
            raise RuntimeError("LiveKit configuration unavailable")

    def generate_token(self, room_name, participant_identity, participant_name=None):
        self.check()
        grant = api.VideoGrants(room_join=True, room=room_name, can_publish=True,
            can_publish_sources=["microphone"], can_subscribe=True, can_publish_data=False)
        return (api.AccessToken(settings.LIVEKIT_API_KEY, settings.LIVEKIT_API_SECRET)
                .with_identity(str(participant_identity)).with_grants(grant)
                .with_ttl(timedelta(seconds=min(300, max(30, settings.LIVEKIT_TOKEN_TTL)))).to_jwt())

    def client(self):
        self.check()
        return api.LiveKitAPI(url=settings.LIVEKIT_URL.replace("wss://", "https://", 1),
                              api_key=settings.LIVEKIT_API_KEY, api_secret=settings.LIVEKIT_API_SECRET)

    async def participants(self, room):
        async with self.client() as client:
            try:
                result = await client.room.list_participants(api.ListParticipantsRequest(room=room))
                return {p.identity for p in result.participants if p.state == api.ParticipantInfo.ACTIVE}
            except TwirpError as exc:
                if exc.code == "not_found":
                    return set()
                raise

    async def close(self, room, identities):
        async with self.client() as client:
            failed = False
            for identity in identities:
                try:
                    await client.room.remove_participant(api.RoomParticipantIdentity(
                        room=room, identity=str(identity)))
                except TwirpError as exc:
                    failed |= exc.code != "not_found"
                except Exception:
                    failed = True
            try:
                await client.room.delete_room(api.DeleteRoomRequest(room=room))
            except TwirpError as exc:
                if exc.code != "not_found":
                    raise
            if failed:
                raise RuntimeError("Participant cleanup incomplete")


livekit_service = LiveKitService()
