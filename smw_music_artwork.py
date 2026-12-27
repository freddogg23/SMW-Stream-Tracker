"""Original-game soundtrack covers for the dashboard. Call load_cover on a worker."""
from __future__ import annotations

import hashlib
import html
import io
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import threading
import time
import unicodedata
from urllib.parse import urlencode, urlsplit
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from PIL import Image


# Direct references to soundtrack releases in MusicBrainz. These include
# Nintendo Music (series 1f934806-f246-498b-9559-2a6b19281c17) and official
# multi-game soundtracks. Only a front-cover thumbnail is requested.
COVERS = {
    "51 Worldwide Games": "release/6de29c77-50d6-4c18-a678-c233d29b6591",
    "Animal Crossing": "release/fbb24388-7155-4e41-943c-46a03e51263b",
    "Animal Crossing: New Horizons": "release/263f7ed3-60c2-4251-ac7d-6da3f8691256",
    "Animal Crossing: New Leaf": "release/92701d88-fe05-4aa5-af0a-ed64db822a2b",
    "Balloon Fight": "release/f182d358-9d1a-42e8-be8b-641d2a2b5f9a",
    "Brain Age: Train Your Brain in Minutes a Day!": "release/4ebe7250-747a-4d45-b3a5-26ef8206f536",
    "Captain Toad: Treasure Tracker": "release/37234086-2755-4d4f-bac9-eea78f5d7533",
    "Chrono Trigger": "release-group/c19cb7ee-6bf5-4571-adf0-50eb56144bcd",
    "Clu Clu Land": "release/47fc5349-e1c8-4098-b710-ad6b34cecc7a",
    "Clubhouse Games: 51 Worldwide Classics": "release/66766c22-6b43-4a20-b07c-e8ff25b5298c",
    "Deltarune": "release/a33c977d-3cfc-4bb3-88ee-019149ce465e",
    "Deltarune Chapter 1": "release/5478261b-509b-414f-a272-09eca5fa13be",
    "Deltarune Chapter 2": "release/44625de7-2aee-4986-bb98-202542fc1556",
    "Deltarune Chapter 3": "release/6d8b14e2-95b8-4a30-8be3-3c25ed0c4890",
    "Deltarune Chapter 4": "release/6d8b14e2-95b8-4a30-8be3-3c25ed0c4890",
    "Deltarune Chapters 3+4": "release/6d8b14e2-95b8-4a30-8be3-3c25ed0c4890",
    "Devil World": "release/9b69dffb-9cb4-491c-b289-407b0d72671a",
    "Donkey Kong": "release/d7c3ac40-adf7-4564-97f2-36cfc99f479a",
    "Donkey Kong 3": "release/a9744118-79dd-4fed-a237-27e3b9736869",
    "Donkey Kong 64": "release/4950fb90-c3a1-4aa6-86e1-ad5d64d422ed",
    "Donkey Kong Bananza": "release/f2c8fb55-27c4-4b8d-a316-8c1bb588b7d0",
    "Donkey Kong Country": "release/7dbf0db7-41c8-4cec-b771-26fbc7f444f9",
    "Donkey Kong Country 2: Diddy's Kong Quest": "release/6fba944e-1649-41de-932e-c58c2a464b39",
    "Donkey Kong Country 3: Dixie Kong's Double Trouble!": "release/c967e7d8-f9ab-402f-a682-326d18ff827f",
    "Donkey Kong Jr.": "release/5fe083f3-cfaf-4596-bfe6-008503cf585f",
    "Donkey Kong Jr. Math": "release/89162505-12f5-40e6-9480-a9046d4d7577",
    "Dr Kawashima's Brain Training: How Old Is Your Brain?": "release/5e166c27-83e9-45c3-b63a-5646770d496d",
    "Dr. Mario (Game Boy)": "release/f0bcac65-514f-4af6-9e16-66dd2082f6d0",
    "Dr. Mario (NES)": "release/5d784423-cd46-44b6-a60b-07d74fbea295",
    "Duck Hunt": "release/d4d060fa-0ded-4317-abee-9c4af61034d4",
    "EarthBound": "release/fb81b3f2-9854-453a-b9db-836c41e1ab98",
    "Excitebike": "release/2edf676d-6774-456e-963a-96b3c4056cdc",
    "F-ZERO 99": "release/4318d9db-fbc9-4895-9bd2-a100cdc22928",
    "F-Zero": "release/21a15a4a-97f6-4dc1-80a7-9bd297cdf637",
    "F-Zero X": "release/682747c5-2f71-411f-9a88-fcd15641f022",
    "F1 Race": "release/09e68419-2812-435c-acd2-52d4d70a437f",
    "Final Fantasy IV": "release/0e114e20-d8f3-4f25-a8bb-9c77f072aaf1",
    "Final Fantasy V": "release/6eb04e0d-2aaa-4209-b4ac-ca9df5a8ffe5",
    "Final Fantasy VI": "release/d65a9f8a-c58d-42b6-aba4-9d31f65999eb",
    "Final Fantasy VII": "release/334dfde7-2711-3c28-9f15-ccaedc2f6d93",
    "Fire Emblem Awakening": "release/f6445bd6-9973-4355-92fe-242a122e8628",
    "Fire Emblem Engage": "release/2eb0ee2e-4d93-440b-989b-f31a50876f8c",
    "Fire Emblem: Path of Radiance": "release/b18935a4-e114-472c-8091-b3010b9d2dd0",
    "Fire Emblem: The Blazing Blade": "release/3a7abcae-f67b-4ea6-9092-d79b3c3be415",
    "Fire Emblem: Three Houses": "release/6cd7c581-97d1-4910-ade0-4cd12033e543",
    "Galactic Pinball": "release/d545cd51-93fc-406a-859f-459bd5f645f8",
    "Golden Sun": "release/6e273e0a-f0f8-45d7-9a4f-7e56ad02e574",
    "Golden Sun: The Lost Age": "release/441d19de-bc52-4a9f-8748-ffa91d8b924e",
    "Gomoku Narabe Renju": "release/fdbba54a-a603-42bc-a17f-2a5b96c233a2",
    "Gyromite": "release/04ca9f4d-f82c-406d-93ba-e6dab792d1e5",
    "Hogan's Alley": "release/e8a4dcd0-e387-45b2-be2c-416632b392a2",
    "Hyrule Warriors: Age of Imprisonment": "release/330f95a8-d659-4f38-bd7a-fe2642c98a82",
    "Ice Climber": "release/ed5252de-0174-4b70-9d4d-98e368f0bca3",
    "Kid Icarus": "release/9bc98eab-3634-4a5b-8467-453149a009ca",
    "Kid Icarus (Famicom Disk System)": "release/c47886a0-bf81-4094-b694-138e13d67da6",
    "Kirby Air Riders": "release/201069ef-e105-48a0-8571-a8f30c3d6f48",
    "Kirby Star Allies": "release/79a8bd5d-e046-4eae-8655-2fb107cca248",
    "Kirby Super Star Ultra": "release/9594893c-6fb8-4d52-93d9-6580907a7aa4",
    "Kirby and the Forgotten Land": "release/6e743391-13ba-43e1-8c1e-6485c2afdec3",
    "Kirby's Dream Buffet": "release/4c2e1101-4899-4091-9d34-821a10428a44",
    "Kirby's Dream Land": "release/0f8c909c-011a-4266-bc90-d217817f66ea",
    "Kirby's Return to Dream Land": "release/b518b732-cd2f-4281-a728-3d3175452709",
    "Kirby: Planet Robobot": "release/8618059d-78e9-4905-9fca-5abba90a2dac",
    "Luigi's Mansion": "release/4089c240-5e02-4af6-ae5b-d05df8d5b59e",
    "Lylat Wars": "release/628c90e4-52a7-4e9f-81f9-21067dc91f49",
    "Mach Rider": "release/b75edca0-907b-4257-acd9-c9f6dbed62f2",
    "Mah-Jong": "release/b9062b9b-169e-4a38-91f6-74191ca41cda",
    "Mario & Luigi: Brothership": "release/fb9668b6-2f98-41a6-9db5-3fdc8b3097c1",
    "Mario Bros.": "release/a5998c87-84ef-43e5-a952-4f7ed7a8a20e",
    "Mario Clash": "release/dea6cf39-264f-4171-b5ce-39c056ef444f",
    "Mario Kart 64": "release/b3f79c97-99f7-4c12-bdb5-ec06ba64b86b",
    "Mario Kart 7": "release/d0c058fd-1da2-4bc6-9203-ae6d1205037b",
    "Mario Kart 8 Deluxe": "release/e4a6ca5c-efe2-471e-b827-ec2b7b77ab06",
    "Mario Kart DS": "release/ec5e944f-fb5f-4963-a2b2-8627e77ce402",
    "Mario Kart World": "release/1f801bea-955a-4ac7-9c0d-02325f31ce1c",
    "Mario Paint": "release/d52a6390-2fc4-42a6-bdc8-e614f988da8f",
    "Mario Tennis Aces": "release/09394ea3-6272-4ad8-b1d9-5b41bab07263",
    "Mario's Tennis": "release/0f052504-be47-486e-8344-380638e256ca",
    "Mega Man": "release/87c2827a-5f90-44dd-98c9-98f7084f13f1",
    "Mega Man 10": "release/4d60090d-3d65-4b24-93fa-c174922747df",
    "Mega Man 2": "release/87c2827a-5f90-44dd-98c9-98f7084f13f1",
    "Mega Man 3": "release/afe2faee-3588-43de-a8cb-81a3b05abca4",
    "Mega Man 4": "release/87c2827a-5f90-44dd-98c9-98f7084f13f1",
    "Mega Man 5": "release/87c2827a-5f90-44dd-98c9-98f7084f13f1",
    "Mega Man 6": "release/87c2827a-5f90-44dd-98c9-98f7084f13f1",
    "Mega Man 7": "release/a09f76bc-4dc1-4e27-944f-661f8d8aacc0",
    "Mega Man 8": "release/4d60090d-3d65-4b24-93fa-c174922747df",
    "Mega Man 9": "release/6f522c99-2434-4dc3-b0b4-40c82fa581e4",
    "Mega Man X": "release/a6ea3af6-e215-4251-81bc-b851665e3658",
    "Mega Man X2": "release/a6ea3af6-e215-4251-81bc-b851665e3658",
    "Mega Man X3": "release/a6ea3af6-e215-4251-81bc-b851665e3658",
    "Mega Man X4": "release/a6ea3af6-e215-4251-81bc-b851665e3658",
    "Mega Man X5": "release/e68aa4a2-f032-4740-95b8-fb48a0a95b9b",
    "Mega Man X6": "release/a6ea3af6-e215-4251-81bc-b851665e3658",
    "Mega Man X7": "release/a6ea3af6-e215-4251-81bc-b851665e3658",
    "Mega Man X8": "release/8598fadb-2ff2-404d-b2e0-4de878b85d90",
    "Mega Man X: Command Mission": "release/a6ea3af6-e215-4251-81bc-b851665e3658",
    "Metroid": "release/f30a0fd1-5b13-44d8-8ec8-1eaea08c96a6",
    "Metroid (Famicom Disk System)": "release/f30a0fd1-5b13-44d8-8ec8-1eaea08c96a6",
    "Metroid II: Return of Samus": "release/555cbf63-1149-4f77-bb32-d30928783d8d",
    "Metroid Prime": "release/b5306a0b-a179-4c5f-9748-8730781d0e00",
    "New Super Mario Bros.": "release/e9c4eba2-4350-4d4f-9fb1-6c6b44064666",
    "New Super Mario Bros. U Deluxe": "release/0da9c5b2-b9b4-4331-902f-a3f1d117d50e",
    "Paper Mario": "release/debcea8f-d568-4f84-8586-f8b4f0c151ca",
    "Paper Mario: The Origami King": "release/4a5accc5-aa32-4cde-90cc-0f91df9ab2c0",
    "Paper Mario: The Thousand-Year Door (GameCube)": "release/7ea48212-b88c-490f-a3df-22a2b95174f2",
    "Paper Mario: The Thousand-Year Door (Nintendo Switch)": "release/1e2fae69-882a-40ac-860f-2fb38f9148c6",
    "Pikmin": "release/e9b6f819-a8e7-4a8b-b840-7ec13a219671",
    "Pikmin 4": "release/601f6359-18a6-4014-ae92-18a9df4f1404",
    "Pikmin Bloom": "release/6bf7faa8-286d-462c-aed5-851437a492cb",
    "Pilotwings": "release/6ca57b65-d2f8-4723-8071-a663069ea453",
    "Pilotwings 64": "release/3c0e20d2-250e-4859-b2ae-ab57d9c916c2",
    "Pilotwings Resort": "release/bf62cd8c-b486-45b3-b18f-cc3971071ed9",
    "Pokémon FireRed Version and Pokémon LeafGreen Version": "release/76cea791-96c3-4c3c-8d05-7ebbe32a6a40",
    "Pokémon Legends: Arceus": "release/b925dbfa-45bc-4c70-9a74-abb9c232164b",
    "Pokémon Legends: Z-A": "release/c5b6346a-30da-4407-8302-492fc1a912c3",
    "Pokémon Pokopia": "release/0afcc2da-f40b-443c-98a1-256a28c542e7",
    "Pokémon Scarlet and Pokémon Violet": "release/f42696e5-2eb9-49a7-8294-78889c6bae80",
    "Pokémon Sword and Pokémon Shield": "release/bd88eccd-c797-4d1f-ac05-0f2b5cee13db",
    "Princess Peach: Showtime!": "release/216d542d-5ea7-4b65-a475-a85c85420dff",
    "Secret of Mana": "release/2fecf9b4-cc54-4adc-a4ce-c4b8c52c485b",
    "Shin Megami Tensei": "release/37458b57-2bea-45a2-8662-ed2c0e4942be",
    "SimCity": "release/a01d6890-ee3b-4389-b0ac-bd50fffd2c8e",
    "Sonic Adventure": "release/3f51da12-ab9b-4b52-ac8d-d16af02bad97",
    "Sonic Adventure 2": "release/0f0f056a-071d-44e5-a126-d3d61984729f",
    "Sonic CD": "release/4ef1f9af-4115-4c2e-a88f-86f6cb749f98",
    "Sonic Generations": "release/50b6e9d3-8088-4b50-8a80-97f0062d1d49",
    "Sonic Mania": "release/98725118-83aa-48fc-8e11-8315b5a6d27a",
    "Sonic Unleashed": "release/1652884a-7ff1-44b1-8e90-11b09bf5d1e3",
    "Sonic the Hedgehog": "release/c1c1c476-d027-4a69-b288-b79784de9c8f",
    "Sonic the Hedgehog 2": "release/c1c1c476-d027-4a69-b288-b79784de9c8f",
    "Splatoon": "release/6534b019-ed6f-4f0a-9a2e-6bb8792e4401",
    "Splatoon 2": "release/2f25835d-a905-4b4d-b85f-d40373eee45e",
    "Splatoon 3": "release/eb03de4e-0d36-4330-980a-e46bd752c08e",
    "Star Fox": "release/dfdfbe06-e987-4436-b499-1d4c11bbb3d3",
    "Star Fox 64": "release/306b5a2a-47a9-485e-be2b-5b7d1a5c93a5",
    "StreetPass Mii Plaza": "release/b1479999-4dfd-45cd-afa7-4d6fa4c78414",
    "Super Mario 3D World + Bowser's Fury": "release/ac996ad4-5498-4b55-a4b6-ac93c805c0bf",
    "Super Mario 64": "release/0ec36442-56b1-4a2a-9c9b-4f08fe83bbef",
    "Super Mario Bros.": "release/4fccc9f0-aaf5-42d8-8fe4-106092c4e270",
    "Super Mario Bros. 2": "release/8295a9b0-9ede-4a36-ad88-1cc5a273d689",
    "Super Mario Bros. 3": "release/a04a12d8-2a14-4709-afe6-5c5043ff115a",
    "Super Mario Bros. Wonder": "release/3861259c-ab57-421f-9220-f4251f81bf15",
    "Super Mario Galaxy": "release/0e61ae4a-c3bb-44b2-b240-f484c305c809",
    "Super Mario Galaxy 2": "release/600c707e-390d-4cb6-a6f7-62a9bf5cf414",
    "Super Mario Kart": "release/04953f13-dbcd-4454-bcf6-0f82dd1e5c1a",
    "Super Mario Land": "release/975f1b4f-ae64-474c-9530-357764175118",
    "Super Mario Land 2: 6 Golden Coins": "release/20f3da62-3e65-4a0b-bc54-fa0daad1a1c1",
    "Super Mario Odyssey": "release/0cae19d6-3b6b-46a3-a9fd-78da0297be14",
    "Super Mario Party Jamboree": "release/d6b3a116-b469-4329-a3e9-1e6312d80dd1",
    "Super Mario RPG: Legend of the Seven Stars": "release/fc86b925-f850-4cb2-9b2c-692f496cfbbd",
    "Super Mario Sunshine": "release/1db0bb1e-e5ff-431f-b11e-613bee53af3d",
    "Super Mario World": "release-group/45b62538-fed9-3387-b3f8-84a2dcf11500",
    "Super Mario World 2: Yoshi's Island": "release-group/ef810769-777e-33ea-8f91-c2451eaa71db",
    "Super Metroid": "release/e518607c-c375-4f89-813a-88dcbdd8542c",
    "Teleroboxer": "release/34f562f3-c30e-47cb-a60a-449ab1cf5fc4",
    "Tetris (Game Boy)": "release/9e28f867-6874-4f85-a293-3b7cd3d9c039",
    "Tetris (NES)": "release/770413da-15e0-4673-8260-ff69f604a704",
    "The Legend of Zelda": "release/36839f34-ad0b-41fe-949a-4e157ffd9c20",
    "The Legend of Zelda (Famicom Disk System)": "release/05599485-bd19-4414-8ca3-3ac3e5849aac",
    "The Legend of Zelda: A Link Between Worlds": "release/570e927e-1a0d-43b1-9d15-6bd01580ceb0",
    "The Legend of Zelda: A Link to the Past": "release/4ae0323b-3aee-4013-acbb-6b227328fe16",
    "The Legend of Zelda: Breath of the Wild": "release/5a8368f9-77d4-4451-805c-1eebb748ff7c",
    "The Legend of Zelda: Majora's Mask": "release/b843bebf-d790-4215-ab70-6089d1644af6",
    "The Legend of Zelda: Ocarina of Time": "release/6f1fef64-bced-4e0a-bc4b-8091a79178ee",
    "The Legend of Zelda: Ocarina of Time 3D": "release/4707457a-c4bd-4b38-a7c0-152e2e14c7d8",
    "The Legend of Zelda: Phantom Hourglass": "release/f679f1ab-cd9c-4e4a-afe2-2c1d105be627",
    "The Legend of Zelda: Skyward Sword": "release/9f9f5a09-c083-4fc6-8dde-5e888686e170",
    "The Legend of Zelda: Tears of the Kingdom": "release/5ad92fd4-a855-42a2-bede-c66143c4a87f",
    "The Legend of Zelda: The Wind Waker": "release/fb7cd1f6-5801-4411-b3bd-6bb629a5114c",
    "Tomodachi Collection": "release/bd7ec4d5-8133-4ffd-9246-08d3f10641d6",
    "Tomodachi Life": "release/e759f9e8-39d1-445d-adf0-a1f9be2f5441",
    "Tomodachi Life: Living the Dream": "release/95089b15-28d0-46ec-aa97-6628cfeafd51",
    "Trials of Mana": "release-group/2a26abae-ea1e-3423-90f7-cf2f4dd8c3ae",
    "Undertale": "release/43cd19c0-0f8c-49d1-aac0-b096d48749c6",
    "Urban Champion": "release/fd7f89f7-9c5c-44d9-9e8e-7909a284d492",
    "Virtual Boy Wario Land": "release/aec19e4c-3372-4edd-87b5-3d008e140dd5",
    "Wario Land: Super Mario Land 3": "release/7a70f6c8-cfcd-45ed-b057-eea377740e53",
    "WarioWare, Inc.: Mega Microgame$!": "release/34c21fe6-c659-41e6-9fd9-9c2f2c3188c3",
    "WarioWare, Inc.: Minigame Mania": "release/c5580714-869b-4f45-abbb-f6e61ecb04e5",
    "WarioWare: Move It!": "release/72704c25-0313-4580-83b4-4d599a74a79a",
    "Wave Race 64": "release/8897224c-3262-4ec2-8e77-5d08435ca7ce",
    "Wii Channels": "release/ddc73625-edaa-4bd5-bfb5-c625df6fbb27",
    "Wii Fit Plus": "release/798797f4-00a6-40c6-ac36-3b75f0c3871e",
    "Wii Party": "release/c27aad05-df94-49dd-8792-ce07a4bdc9ed",
    "Wii Sports": "release/d3052a09-5eb9-42ab-889a-145e86f8bd13",
    "Wii Sports Resort": "release/15c619b5-510b-4711-8771-be791a315a14",
    "Wild Gunman": "release/657f65e4-dd10-4cb4-af6a-1923c1afb695",
    "Yoshi (Game Boy)": "release/cb33761e-5227-4dab-af1a-07bfcf47f5bb",
    "Yoshi (NES)": "release/f39966f7-1529-492a-aef5-15ba8eefbbba",
    "Yoshi's Crafted World": "release/be92f8ef-066e-4391-958c-0ee8ad50d703",
    "Yoshi's Story": "release/92af76a6-58dc-4ac6-9a14-e6ba90e9383d",
    "Zelda II: The Adventure of Link": "release/c372e751-053b-4c07-9ece-7aade39d3c8a",
    "Zelda II: The Adventure of Link (Famicom Disk System)": "release/350ada04-e892-483b-9f34-92e3c1753124",
    "nintendogs": "release/3fface59-a158-4128-8cad-dab12c8f63dd"
}

_ALIASES = {
    "SMW": "Super Mario World",
    "SMW2": "Super Mario World 2: Yoshi's Island",
    "Yoshi's Island": "Super Mario World 2: Yoshi's Island",
    "SMW2: Yoshi's Island": "Super Mario World 2: Yoshi's Island",
    "SMB": "Super Mario Bros.",
    "Super Mario Bros. 1": "Super Mario Bros.",
    "SMB1": "Super Mario Bros.",
    "SMB2": "Super Mario Bros. 2",
    "SMB3": "Super Mario Bros. 3",
    "SM64": "Super Mario 64",
    "SMRPG": "Super Mario RPG: Legend of the Seven Stars",
    "Super Mario RPG": "Super Mario RPG: Legend of the Seven Stars",
    "DKC": "Donkey Kong Country",
    "DKC1": "Donkey Kong Country",
    "DKC2": "Donkey Kong Country 2: Diddy's Kong Quest",
    "Donkey Kong Country 2": "Donkey Kong Country 2: Diddy's Kong Quest",
    "DKC3": "Donkey Kong Country 3: Dixie Kong's Double Trouble!",
    "Donkey Kong Country 3": "Donkey Kong Country 3: Dixie Kong's Double Trouble!",
    "Donkey Kong Country 3: Dixie's Double Trouble!": "Donkey Kong Country 3: Dixie Kong's Double Trouble!",
    "Paper Mario: The Thousand-Year Door": "Paper Mario: The Thousand-Year Door (GameCube)",
    "Super Mario Land 2": "Super Mario Land 2: 6 Golden Coins",
    "Super Mario Advance 3: Yoshi's Island": "Super Mario World 2: Yoshi's Island",
    "Super Mario Advance 4: Super Mario Bros. 3": "Super Mario Bros. 3",
    "Zelda: A Link to the Past": "The Legend of Zelda: A Link to the Past",
    "Zelda: Ocarina of Time": "The Legend of Zelda: Ocarina of Time",
    "Shin Megami Tensei I": "Shin Megami Tensei",
    "SMT": "Shin Megami Tensei",
    "Seiken Densetsu 2": "Secret of Mana",
    "Seiken Densetsu 3": "Trials of Mana",
    "Mother 2": "EarthBound",
    "FFIV": "Final Fantasy IV",
    "FFV": "Final Fantasy V",
    "FFVI": "Final Fantasy VI",
    "FFVII": "Final Fantasy VII",
    "Final Fantasy 4": "Final Fantasy IV",
    "Final Fantasy 5": "Final Fantasy V",
    "Final Fantasy 6": "Final Fantasy VI",
    "Final Fantasy 7": "Final Fantasy VII",
    "Sonic 1": "Sonic the Hedgehog",
    "Sonic 2": "Sonic the Hedgehog 2",
    "Sonic the Hedgehog CD": "Sonic CD",
}
_ALBUM = re.compile(
    r"[\s(:\-–—]+(?:(?:original|official)\s+)?(?:(?:video\s+)?game\s+)?"
    r"(?:sound\s*track|ost|original sound version)\)?$", re.I
)


def _key(title):
    return "".join(ch for ch in unicodedata.normalize("NFKC", title).casefold() if ch.isalnum())


_NAMES = {_key(name): name for name in COVERS}
_NAMES.update({_key(name): full for name, full in _ALIASES.items()})
_PLATFORM = re.compile(r"(?:\s*[\[(](?:SNES|SFC|NES|N64|GBA?|GBC|NDS|PS[X1-5]|Genesis|Mega Drive)[\])])$", re.I)


def original_game(song: dict) -> str:
    """Read only the song's source prefix. A ROM or hack name is never a source."""
    if not isinstance(song, dict):
        return ""
    if song.get("stock") is True:
        return "Super Mario World"
    title = song.get("title")
    if not isinstance(title, str):
        return ""
    title = " ".join(html.unescape(title).split())
    parts = re.split(r" [-–—] ", title, maxsplit=1)
    game = _ALBUM.sub("", parts[0]).strip()
    if len(parts) == 1 and game == title:
        return ""
    name = _key(game)
    if name in _NAMES:
        return _NAMES[name]
    game = _PLATFORM.sub("", game).strip()
    name = _key(game)
    if name in _NAMES:
        return _NAMES[name]
    if name == "blackmatrix00":
        return "Black Matrix 00"
    if (len(name) < 3 or len(game) > 100 or any(c in game for c in ("/", "\\", "@", "|"))
            or game.isnumeric() or name in {"unknown", "unknownsong", "original", "custom",
                                            "originalcomposition", "various", "untitled", "misc",
                                            "variousartists", "nintendo", "title", "overworld"}):
        return ""
    return game


_USER_AGENT = "SMWStreamTracker/3.0.0 ( https://github.com/freddogg23/SMW-Stream-Tracker )"
_SEARCH_LOCK = threading.Lock()
_next_search = 0.0
_IMAGE_LIMIT = 512 * 1024
_MISS_TTL = 24 * 3600
COVER_RETRY_SECONDS = 120


class _CoverRedirect(HTTPRedirectHandler):
    """CAA redirects thumbnails to the Internet Archive and its storage hosts."""
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        host = target.hostname or ""
        origin = urlsplit(req.full_url).hostname or ""
        if (not (origin in {"coverartarchive.org", "archive.org"} or origin.endswith(".archive.org"))
                or target.scheme != "https" or target.username is not None
                or target.port not in (None, 443)
                or not (host in {"coverartarchive.org", "archive.org"} or host.endswith(".archive.org"))):
            raise ValueError("Unexpected cover redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _get(url, accept, limit):
    request = Request(url, headers={"User-Agent": _USER_AGENT, "Accept": accept})
    with build_opener(_CoverRedirect()).open(request, timeout=5) as response:
        if response.headers.get_content_type() not in accept.split(", "):
            raise ValueError("Unexpected response type")
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Oversized response")
        return data


def _search(game):
    """Search for official soundtrack albums. Never substitute a fuzzy title."""
    global _next_search
    phrase = game.replace("\\", "\\\\").replace('"', '\\"')
    query = f'releasegroup:"{phrase}" AND secondarytype:soundtrack AND status:official'
    url = "https://musicbrainz.org/ws/2/release-group/?" + urlencode(
        {"query": query, "fmt": "json", "limit": 10}
    )
    with _SEARCH_LOCK:
        wait = _next_search - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _next_search = time.monotonic() + 1.1
        result = json.loads(_get(url, "application/json", 256 * 1024))
    for item in result.get("release-groups", []):
        title = _ALBUM.sub("", item.get("title", ""))
        mbid = item.get("id", "")
        if (_key(title) == _key(game)
                and "Soundtrack" in item.get("secondary-types", [])
                and re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", mbid)):
            return "release-group/" + mbid
    return None


def _alternate_cover(game):
    """Use only exact original soundtrack albums. Never request track or audio data."""
    url = "https://api.deezer.com/search/album?" + urlencode(
        {"q": game + " soundtrack", "limit": 12})
    result = json.loads(_get(url, "application/json", 256 * 1024))
    if "error" in result or not isinstance(result.get("data"), list):
        raise ValueError("Album search unavailable")
    for item in result["data"]:
        title = item.get("title") or ""
        suffix = _ALBUM.search(title)
        if (not suffix or "original" not in suffix.group().casefold()
                or _key(title[:suffix.start()]) != _key(game)
                or item.get("record_type") != "album"):
            continue
        image_url = item.get("cover_medium") or ""
        if re.fullmatch(r"https://cdn-images\.dzcdn\.net/images/cover/[a-f0-9]{32}/250x250[-0-9]*\.jpg",
                        image_url):
            return _decode(_get(image_url, "image/jpeg, image/png, image/webp", _IMAGE_LIMIT))
    return None


def _decode(data):
    with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as source:
        if min(source.size) < 32 or max(source.size) > 512 or getattr(source, "is_animated", False):
            raise ValueError("Unexpected cover dimensions")
        source.thumbnail((250, 250), Image.Resampling.LANCZOS)
        return source.convert("RGBA")


def _save(path, image):
    """Atomically publish a complete thumbnail or a tiny expiring miss marker."""
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as out:
            tmp = Path(out.name)
            if image is not None:
                image.save(out, format="PNG")
        tmp.replace(path)
    except OSError:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def load_cover(folder: Path, game: str) -> Image.Image | None:
    """Return a detached thumbnail or None so the widget keeps its fallback."""
    if not game or not _key(game):
        return None
    game = _NAMES.get(_key(game), game)
    ref = COVERS.get(game)
    token = hashlib.sha256((ref or _key(game)).encode()).hexdigest()
    path = Path(folder) / (token + ".png")
    try:
        with path.open("rb") as stream:
            return _decode(stream.read(_IMAGE_LIMIT))
    except (OSError, ValueError, Image.DecompressionBombError):
        pass
    # Keep successful thumbnails, but ignore old single-provider misses.
    for suffix, ttl in ((".v2.miss", _MISS_TTL), (".v2.retry", COVER_RETRY_SECONDS)):
        try:
            if 0 <= time.time() - path.with_suffix(suffix).stat().st_mtime < ttl:
                return None
        except OSError:
            pass
    image = None
    transient = False
    try:
        ref = ref or _search(game)
        if ref:
            data = _get(f"https://coverartarchive.org/{ref}/front-250",
                        "image/jpeg, image/png, image/webp", _IMAGE_LIMIT)
            image = _decode(data)
    except HTTPError as exc:
        transient = exc.code != 404
    except Exception:
        transient = True
    if image is None:
        try:
            image = _alternate_cover(game)
        except Exception:
            transient = True
    if image is None:
        _save(path.with_suffix(".v2.retry" if transient else ".v2.miss"), None)
        return None
    _save(path, image)
    return image
