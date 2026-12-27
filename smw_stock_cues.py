"""Additional stock cues recognized by their complete normalized AMK sequence.

Audit references are the original stock catalog in smw_stock_music and
the independently verified alternate uploads in smw_music_amk_variants.
The latter include #89917bd6 (Bowser Defeated) and #09577293 (Zoom Out).
Every accepted variant has the complete event and timing signature of
its control, allowing channel reordering within each phrase for Valley
of Bowser Appears. Scene 2 and Scene 3 share the same score. Each was
separately verified by its distinguishing tempo command.

Runtime accepts only these exact pointer-normalized stream digests. The
second key includes instrument, tempo and effect data. Neither the song
number nor a weaker pitch, score or volume fingerprint is a substitute.
"""
from smw_stock_music import verified_stock_title


_CUES = {
    "02bac115bf517bf132fc5eb284e1de7a051d6b5ba3267c49c123f6e2e69ae47f": "Bowser Defeated",
    "2d6393182177c99a2b2e55974d6bd9b54997c85e68d2a636eb3a0c04d6f1c7d3": "Bowser Defeated",
    "5a4d818823b2b3a394be03452f960ae6ba9c58bb789b4647bb64a183a641dba1": "Bowser Defeated",
    "730d5a6cbbde1d217602730c0c2084c585c78d6ed19ee980cbe7e457079cbf74": "Bowser Defeated",
    "8244b67542a29af1a8d9ee545bbb89c9c0fd05757b377de4a1d180a878b16f3e": "Bowser Defeated",
    "b27305da07abca60773f156869271b5527c963eb79ffcdd86cb825d08dcb5bc9": "Bowser Defeated",
    "b4ac60dde02938f32f08385f976d71f73661c0f2ac80ce3a52ac833ca7465546": "Bowser Defeated",
    "f958e40560a4b52fdf1dc8f47ab8af76b127b2f41d7032a8abad7994df4c8cd6": "Bowser Defeated",
    "62caaa3d15c2225934e5d83d87a20aa93d21209cd5e2b45b8cff56fa92edca49": "Bowser Scene 2",
    "94e05693aa6f44b9d02302f9954d41b2dac5e20c133607fccc8db9cd7033d56b": "Bowser Scene 2",
    "9a44829f428780fa68aacfe06dbe016e0ece85eb050eb921ac3fb48ee8459a81": "Bowser Scene 2",
    "bf405abde6a8f2f22197354bb790a30c4f018f8708610ef136230cf8d599610d": "Bowser Scene 2",
    "c0d03e6500c6692e6c08197a6453e117215413d29df8e97a2b13afb851349e18": "Bowser Scene 2",
    "c962547bd03c92768d884a949aec437e42cccb5390cb399699ab407c8d633f53": "Bowser Scene 2",
    "df55d6d0488cfdfbf46f1269e60f4675aea4b8c2474b0bbf1d312cada27e877c": "Bowser Scene 2",
    "f92fc33e67fa77486fbf99d35c3aa45c0c195fd5cde8a7f27499ebc1b374699b": "Bowser Scene 2",
    "0dbeb68e9f41012fd9465fe9a2380ef9c35e2b080600543e23ca86f32f53e99c": "Bowser Scene 3",
    "2a95cd2c9a9f316c0ac27b31e3beed8a71f9eea273f147e8aafab1df03df7a45": "Bowser Scene 3",
    "395254f1a14ef47c558af8ca6b1e501b2f092f59774cebc56a11de7efc766496": "Bowser Scene 3",
    "46034721b5549f5dbc3f84acdc98cc4537e35b3276d7f677b6aec63f503aa3f3": "Bowser Scene 3",
    "83e34dfda79e5e3e2bbb8de46fef5b4c5d5686219279f697ed0ab53975102942": "Bowser Scene 3",
    "b715b36fefbefe05c160afbd206089c2e62d4064fddadcbcb26404e61fde08e7": "Bowser Scene 3",
    "b8d6d476a98cf890c0c498a8617fa518a0026a67dfebe20c7d7be6c8aeba6257": "Bowser Scene 3",
    "bb2a514f0aa691e335da3460967d3f122e20664a3dd6f81e449c4e3468f4f1a0": "Bowser Scene 3",
    "4951fe8a3ed33c5baa3c6ca4e141ff7eabaa4382f8f7a5e8c3df49a4c2ccb754": "Bowser Zoom In",
    "4ac3b65d09e23883c1c3f11c298d8291d5e0e2a3380be9502bb6c4526c6a6b82": "Bowser Zoom In",
    "4aec7fff151a436534e694d4c6739a1dc182a77cec5c9897a58a32ab4ccca5e1": "Bowser Zoom In",
    "6b7d8646bc6c732fdc0afe128d2b3a89fe7f149f6423aa58d8c29aa5ec6d7a7f": "Bowser Zoom In",
    "738276d9c121484b0507a3f7c7c39430a1f053d01efdc62e47a46af2b3ae5bd5": "Bowser Zoom In",
    "99320a377689630669cb7e3dca397de9cca702d3c70e734aedb8bf4913fa0716": "Bowser Zoom In",
    "cdb02547e3000a28a86ae6ce0a55ceacc705e19a0d8d55309e7eece040692c78": "Bowser Zoom In",
    "ee63a65f741a124b4cea031f74e2e21948a9a1f7999f64f6c26713e15e8b5e52": "Bowser Zoom In",
    "1c9412e2178f6a188b0d56686f91106c6f911e978a786afc8f95182cdcf7968a": "Bowser Zoom Out",
    "20311db19bdae44ca2e7528e6a12a02b1263c480eb75ecbc2e7a470732f4e913": "Bowser Zoom Out",
    "2779af252f22583ee23e25b24abedb9e28bb594971ac03ed2f1e62d8fb91db9b": "Bowser Zoom Out",
    "286372a2da074303d3eebb84731ce2750e54703935d94b3d53b61e777a95c5bb": "Bowser Zoom Out",
    "33ce9d7e456ef7138ad72f5ab6b45d97ed80e4f9af138195145d6643c0cdc341": "Bowser Zoom Out",
    "38345804f53a98fbaeeb7572a85b92245eaf71419a529328200773529b5b29a1": "Bowser Zoom Out",
    "947d0d192afcdb0bc07274daf2787547cac8c6aadbbb7e4a0f40ed214bf00113": "Bowser Zoom Out",
    "97cc32135e65aad12bd0e4f29d076e7bd4c0694ffcc0e48d55dbd342641927e5": "Bowser Zoom Out",
    "b7e4fea11cd41434647238cd72396b9f11e802ce2d8cea5dbd1bcd14fac01a4f": "Bowser Zoom Out",
    "b83050019feb920784277d42afcc86633f8d42dc6d3adc2b3246b77083a7a060": "Bowser Zoom Out",
    "c4e51cb7a9ec7c8b2c09a58a3ee492c18bdbdee1739b675a1a3b59248ebcd7d9": "Bowser Zoom Out",
    "cd3ce89390387bb7df46c7ed60d7e955e8e1b64865c4a88f98c70ea5ccd968e4": "Bowser Zoom Out",
    "e6082e47db9b47f1de8b8054f0f8f247e3b4f950ef4d73bbd70de772b0ed03a7": "Bowser Zoom Out",
    "3206bd48c469bdf5e7be03001930daa9ebc8c0500d390426581a99d10c58c280": "Egg is rescued",
    "76d080d661f70c6ba09c6215025f9615c148c04b29c47b0134f6a224a3dd3677": "Egg is rescued",
    "8f4298602d5b641c612b10beeb01a3371076fb00a97aaae913a8f5279e5ebd8b": "Egg is rescued",
    "9a8f82b92f2e9eabbe54067a6b4ebbbad5a27dd3a9601b28ef9c7cad1ada9ee3": "Egg is rescued",
    "9af2af34dfdbc9f5b5d106723691ae0c7181af31042f4114a66f3656a5b00087": "Egg is rescued",
    "b4f43a4de875b88b667be294696c05bde3b781c64100ee09cd0ee81e8abdff76": "Egg is rescued",
    "d6259af2a6c09738c8918ab8120fe3a709025c529bdcae5d8da879f4bd2296bc": "Egg is rescued",
    "e54410b04f9d59d61e96e7b63dd82f4bc24da6e189026130bd7c59e4cda76587": "Egg is rescued",
    "eba95d3638822f2ff1a0635ff89944b08d7c6178bf59f14a7dd77cb1865b5ddf": "Egg is rescued",
    "36fe26b3db786ee5a853f6b4270918868bdc2849ea9b34700a460ea3ddebcd41": "Valley of Bowser Appears",
    "520e634e4b74ed40e6112c6e8036395655dff3d53497af96c5d9545846d87b92": "Valley of Bowser Appears",
    "5f9a5ff239497c1d0fd800348fd549ccbec9192961020825968a1b4142f5d919": "Valley of Bowser Appears",
    "8f1c7e63227e5ad88ef5c5ac9e3cb8d947f0d56cd65a5e1cf4239fb2e6d13be7": "Valley of Bowser Appears",
    "a9d768ceb0e3186d6647cc1d972fa130578580606ba0e0b02cca61aa5eca5f24": "Valley of Bowser Appears",
    "aa008a6b8a4536fb0278d2d6556a9f8cc55193d3879f90e0a86b27a3112235bd": "Valley of Bowser Appears",
    "b79e755217c7e0c2cd3ca0b94aaccd3a7f8532ad8dd3f4181ddade4b4778190a": "Valley of Bowser Appears",
    "bccf75461a852dc9eca80be1becd98b64030cc5ee8a6889986f8e6d09d684831": "Valley of Bowser Appears",
    "c639b962649a876a02e2cb94e63d63b9b57fce13c22139d2aa843d7d29a8eaf3": "Valley of Bowser Appears",
    "d340700a95f330604ea5f5fb3163ffaa94e5e4a429a45d0bc0344b4f2cdb1343": "Valley of Bowser Appears",
    "f26a4f300056c9af9d6e3bba9bffa8f261734cd7c43bd6a4ec971950b9a40893": "Valley of Bowser Appears",
    "2b7b2396dca64133c5aad6afe1a5338d49f1bbe52348cbff4da5532196315503": "Yoshis' Home",
    "493fe532a8ae0cb72a3b30773f05f02545be070a40b21bf65038306c3ce90de4": "Yoshis' Home",
    "6265ce2a52ffbf7464792827b1b7beb814147fd053abdd2f06adc8850c9360a5": "Yoshis' Home",
    "9e90fa326ed0ca72657314ef6cbfc4e92d434e9385f5f1c9158419c9d56ac100": "Yoshis' Home",
    "b4b72910540549a8a2c1cc55e39d0fb4fb7c84dba0a2740e8ed4666de0547c8e": "Yoshis' Home",
    "b59e6866450a4f1e2b6877574e83a238ab31e2835115d972c42456de2adbb8ca": "Yoshis' Home",
    "b7ec2ff4512e657bcf1cedd6639c7b77684a46ee1cb51f1bf73b613d4f447a60": "Yoshis' Home",
    "c2f23d6aa89ab817b15981b56c186ce139c086b2631f0b8621267c3c19ed7fe2": "Yoshis' Home",
    "d159a97aff4e8ceb12bbc959040c513a91fd6a242fae7889feee1915643fbdb7": "Yoshis' Home",
    "e736d6620e0d52115acbb076f91ad95d375e5f03a90b7f5c3836ceaddbc03030": "Yoshis' Home",
}


def stock_cue(keys):
    """Recognize relocated variants independently of slot, room or game."""
    if not keys or len(keys) < 2:
        return None
    name = _CUES.get(keys[1])
    return verified_stock_title(name) if name else None
