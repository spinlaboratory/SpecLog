from datetime import datetime
import numpy as _np


class LiveData:
    def updateDataToDict(self, names: list, data, d: dict, hours: int = 0):
        """
        Add data to target dictionary based on name

        Args:
            names (list): list of key (name) to add to target dictionary
            data: csv read data
            d (dict): target dictionary to add data
            hours (int): the limited hours saved in this dictionary, greater than 0 means no hour limit

        Return:
            d (dict): target dictionary with added data
        """

        # convert name from alias:
        # temporary dictionary
        td = {name.strip(): val.strip() for name, val in zip(names, data)}
        if "Date" not in td or "Time" not in td:
            self.debugLogger.warning("Ignoring incomplete log row: %r", data)
            return d

        # create empty list if key not exists in dictionary
        for name in td.keys():
            if name not in d.keys():
                d[name] = [_np.nan] * len(d["Date"])

        for name in d.keys():
            if name in ["Date", "Time"]:
                td[name] = td[name].strip()
            elif name == "Seconds":
                td[name] = self.getXAxisFromTime(td["Date"].strip(), td["Time"].strip())
            elif name in td and td[name] != "nan":
                try:
                    if name in self.bit_channels:
                        td[name] = str(td[name])
                    else:
                        td[name] = float(td[name])
                except (TypeError, ValueError):
                    td[name] = _np.nan
            elif name:
                td[name] = _np.nan

            d[name].append(td[name])
        self.latest_data = td

        return d

    def getXAxisFromTime(self, date: str, time: str):
        """
        Convert Date and Time string to the seconds from 1970/1/1

        Use seconds as X axis

        Args:
            date (str): in format %Y-%m-%d
            time (str): in format %H:%M:%S

        Returns:
            seconds (int): seconds from 1970/1/1
        """

        string = date + " " + time  # in format '%Y-%m-%d %H:%M:%S'
        datetime_object = datetime.strptime(string, "%Y-%m-%d %H:%M:%S")
        delta = datetime_object - datetime(1970, 1, 1)

        return int(delta.total_seconds())

    def getAlias(self, name: str = None):
        """
        Get alias and assign it to the name

        Args:
            name (str, option): if name is provided, return the alias, otherwise get alias by name dict

        Returns:
            alias (str): an alias
        """
        if not name:  # generate alias dictionary
            self.alias_by_name = {}  # {name: alias}
            for device in self.device_config:
                for name, info in self.commands[device].items():
                    if info["alias"]:
                        self.alias_by_name[name] = info["alias"]
                    else:
                        self.alias_by_name[name] = name

            return True
        else:
            return self.alias_by_name[
                name
            ]  # this is the special case that the name is actually variable name

    def convertNames(self, names: list):
        """
        Convert a list of name to a list of alias
        Args:
            Names (list): a list of name

        Returns:
            Names (list): a list of name from alias
        """

        for i in range(len(names)):
            if names[i].strip() in [
                "Date",
                "Time",
                "Seconds",
            ]:  # not consider x-axis labels
                pass
            else:
                raw_name = names[i].strip()
                names[i] = self.alias_by_name.get(raw_name, raw_name)

        return names

    def getCommandInfoByName(self):
        """
        Get commands returns information: [min, max, static, bit_static]
        """

        self.command_info_by_name = {}
        for device in self.device_config:
            for name, info in self.commands[device].items():
                name = self.getAlias(name)  # convert to alias
                self.command_info_by_name[name] = [None, None, None, None]
                self.command_info_by_name[name][0] = info["min"]
                self.command_info_by_name[name][1] = info["max"]
                self.command_info_by_name[name][2] = info["static"]
                if info['bit_static']:
                    self.command_info_by_name[name][3] = self.convertStringtoBit(info['bit_static'], info['bits'], True)
